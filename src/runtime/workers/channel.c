#include "channel.h"
#include "port.h"
#include "reply.h"
#include "transfer.h"

#include "../tasks/tasks.h"

#include <pthread.h>

/* Channels of std.worker (SEP-045): many senders, one receiver, and at most `capacity` messages between them.
 *
 * The channel and the messages belong to no worker. Each worker has handles of its own, whose counts only it
 * touches. A message is a value that nothing else refers to, so any thread can free it. */

enum { LARGEST_CAPACITY = 1 << 20 };

typedef struct message {
    struct message *next;
    max_align_t value[];
} message;

/* A send or a recv that waits. The channel has a list of each, oldest first. */
typedef struct channel_wait {
    sigil_wake wake;
    struct channel_wait *previous;
    struct channel_wait *next;
    sigil_port *port;
    const sigil_message_type *type;
    /* NULL once the Task is cancelled. Only its own worker touches this. */
    sigil_task *task;
    struct channel_request *request;
    /* The rest is under the lock of the channel until the wait leaves its list. */
    uint8_t is_queued;
    uint8_t is_closed;
    /* What a send wants to put in, or what a recv got. */
    message *item;
} channel_wait;

typedef struct {
    channel_wait *first;
    channel_wait *last;
} wait_list;

typedef struct {
    pthread_mutex_t lock;
    const sigil_message_type *type;
    uint32_t capacity;
    uint32_t count;
    message *first;
    message *last;
    wait_list sending;
    wait_list receiving;
    /* Handles in every worker, and in messages on their way. */
    uint64_t senders;
    uint8_t has_receiver;
    uint8_t is_closed;
} channel;

/* A Sender or a Receiver. The count is the first field: sigil_transfer relies on it. */
typedef struct channel_end {
    uint64_t refcount;
    /* NULL once this worker has lost the end. */
    channel *channel;
    const sigil_message_type *type;
    uint8_t is_receiver;
    uint8_t is_adopted;
    struct channel_end *previous;
    struct channel_end *next;
} channel_end;

typedef channel_end sigil_sender;
typedef channel_end sigil_receiver;

typedef struct channel_request {
    channel_end *end;
    const sigil_worker_reply *reply;
    channel_wait *wait;
    message *item;
} channel_request;

typedef struct {
    uint8_t ok;
    sigil_sender *sender;
    sigil_receiver *receiver;
    std_error error;
} channel_result;

/* The ends that this worker has. */
static _Thread_local channel_end *own_ends;

/* Messages. The functions that take a channel need its lock, unless they say otherwise. */

/* Without the lock: a value can hold ends of other channels. */
static void free_messages(const sigil_message_type *type, message *item) {
    while (item != NULL) {
        message *next = item->next;
        sigil_message_release(type, item->value);
        free(item);
        item = next;
    }
}

static void put_last(channel *target, message *item) {
    item->next = NULL;
    *(target->last != NULL ? &target->last->next : &target->first) = item;
    target->last = item;
    ++target->count;
}

static void put_first(channel *target, message *item) {
    item->next = target->first;
    target->first = item;
    if (target->last == NULL) target->last = item;
    ++target->count;
}

static message *take_first(channel *source) {
    message *item = source->first;
    if (item == NULL) return NULL;
    source->first = item->next;
    if (source->first == NULL) source->last = NULL;
    --source->count;
    item->next = NULL;
    return item;
}

/* Waits */

static void add_wait(wait_list *list, channel_wait *wait) {
    wait->is_queued = 1;
    wait->previous = list->last;
    *(list->last != NULL ? &list->last->next : &list->first) = wait;
    list->last = wait;
}

static void remove_wait(wait_list *list, channel_wait *wait) {
    wait->is_queued = 0;
    *(wait->previous != NULL ? &wait->previous->next : &list->first) = wait->next;
    *(wait->next != NULL ? &wait->next->previous : &list->last) = wait->previous;
}

static void free_wait(channel_wait *wait) {
    sigil_port_release(wait->port);
    free(wait);
}

/* Take the oldest wait off a list and wake its worker. */
static void wake_first(wait_list *list, message *item, uint8_t is_closed) {
    channel_wait *wait = list->first;
    remove_wait(list, wait);
    wait->item = item;
    wait->is_closed = is_closed;
    /* A worker takes its waits off the channel before its port closes, so this cannot fail. */
    if (!sigil_port_post(wait->port, &wait->wake)) abort();
}

/* Give a message to a recv that waits, or to the queue. */
static void deliver(channel *target, message *item) {
    if (target->receiving.first != NULL) {
        wake_first(&target->receiving, item, 0);
    } else {
        put_last(target, item);
    }
}

/* End every wait of a channel whose senders are gone or have closed it. Returns the messages of the sends. */
static message *close_channel(channel *target) {
    target->is_closed = 1;
    message *unsent = NULL;
    while (target->sending.first != NULL) {
        message *item = target->sending.first->item;
        item->next = unsent;
        unsent = item;
        wake_first(&target->sending, NULL, 1);
    }
    while (target->receiving.first != NULL) wake_first(&target->receiving, NULL, 1);
    return unsent;
}

/* Ends */

static channel_end *new_end(channel *target, const sigil_message_type *type, uint8_t is_receiver) {
    channel_end *end = allocate(sizeof(*end));
    end->refcount = 1;
    end->channel = target;
    end->type = type;
    end->is_receiver = is_receiver;
    return end;
}

void sigil_channel_end_adopt(channel_end *end) {
    if (end->is_adopted) return;
    end->is_adopted = 1;
    end->next = own_ends;
    if (own_ends != NULL) own_ends->previous = end;
    own_ends = end;
}

static void disown(channel_end *end) {
    if (!end->is_adopted) return;
    end->is_adopted = 0;
    *(end->previous != NULL ? &end->previous->next : &own_ends) = end->next;
    if (end->next != NULL) end->next->previous = end->previous;
    end->previous = end->next = NULL;
}

/* The channel loses one of its ends, and goes with the last one. */
static void leave_channel(channel_end *end) {
    channel *target = end->channel;
    if (target == NULL) return;
    end->channel = NULL;
    message *dropped = NULL;
    pthread_mutex_lock(&target->lock);
    message *unsent = NULL;
    if (end->is_receiver) {
        target->has_receiver = 0;
        dropped = target->first;
        target->first = target->last = NULL;
        target->count = 0;
        unsent = close_channel(target);
    } else if (--target->senders == 0) {
        unsent = close_channel(target);
    }
    uint8_t is_last = target->senders == 0 && !target->has_receiver;
    pthread_mutex_unlock(&target->lock);
    /* From here on another worker can free the channel, unless this was the last end. */
    free_messages(end->type, dropped);
    free_messages(end->type, unsent);
    if (!is_last) return;
    pthread_mutex_destroy(&target->lock);
    free(target);
}

static void retain_end(channel_end *end) {
    if (end != NULL) ++end->refcount;
}

static void release_end(channel_end *end) {
    if (end == NULL || --end->refcount > 0) return;
    disown(end);
    leave_channel(end);
    free(end);
}

void sigil_sender_retain(sigil_sender *sender) {
    retain_end(sender);
}

void sigil_sender_release(sigil_sender *sender) {
    release_end(sender);
}

void sigil_receiver_retain(sigil_receiver *receiver) {
    retain_end(receiver);
}

void sigil_receiver_release(sigil_receiver *receiver) {
    release_end(receiver);
}

/* The waits of a worker that has trapped are never woken: nothing of it runs again. Returns their messages, which
 * can hold an end of this channel, so the caller frees them without the lock. */
static message *drop_waits(wait_list *list, const sigil_port *port, message *unsent) {
    for (channel_wait *wait = list->first, *next; wait != NULL; wait = next) {
        next = wait->next;
        if (wait->port != port) continue;
        remove_wait(list, wait);
        if (wait->item != NULL) {
            wait->item->next = unsent;
            unsent = wait->item;
        }
        free_wait(wait);
    }
    return unsent;
}

void sigil_channels_leave(void) {
    const sigil_port *port = sigil_port_known();
    while (own_ends != NULL) {
        channel_end *end = own_ends;
        disown(end);
        if (end->channel != NULL && port != NULL) {
            pthread_mutex_lock(&end->channel->lock);
            message *unsent = drop_waits(&end->channel->sending, port, NULL);
            unsent = drop_waits(&end->channel->receiving, port, unsent);
            pthread_mutex_unlock(&end->channel->lock);
            free_messages(end->type, unsent);
        }
        leave_channel(end);
    }
}

/* Transfer */

sigil_sender *sigil_sender_share(sigil_sender *sender) {
    channel *target = sender->channel;
    if (target != NULL) {
        pthread_mutex_lock(&target->lock);
        ++target->senders;
        pthread_mutex_unlock(&target->lock);
    }
    return new_end(target, sender->type, 0);
}

/* The new handle gets the end. A recv that waits here has nothing left to wait for. */
sigil_receiver *sigil_receiver_share(sigil_receiver *receiver) {
    channel *target = receiver->channel;
    receiver->channel = NULL;
    disown(receiver);
    if (target != NULL) {
        pthread_mutex_lock(&target->lock);
        while (target->receiving.first != NULL) wake_first(&target->receiving, NULL, 1);
        pthread_mutex_unlock(&target->lock);
    }
    return new_end(target, receiver->type, 1);
}

/* Natives */

void sigil_worker_channel(int32_t capacity, const sigil_message_type *type, channel_result *result) {
    *result = (channel_result){0};
    if (capacity < 1 || capacity > LARGEST_CAPACITY) {
        result->error = new_error(because(WORKER_INVALID_ARGUMENT),
                                  text("channel: the capacity must be from 1 to 1048576"));
        return;
    }
    channel *made = allocate(sizeof(*made));
    if (pthread_mutex_init(&made->lock, NULL) != 0) abort();
    made->type = type;
    made->capacity = (uint32_t)capacity;
    made->senders = 1;
    made->has_receiver = 1;
    result->ok = 1;
    result->sender = new_end(made, type, 0);
    result->receiver = new_end(made, type, 1);
    sigil_channel_end_adopt(result->sender);
    sigil_channel_end_adopt(result->receiver);
}

void sigil_worker_close(sigil_sender *sender) {
    channel *target = sender->channel;
    if (target == NULL) return;
    pthread_mutex_lock(&target->lock);
    message *unsent = close_channel(target);
    pthread_mutex_unlock(&target->lock);
    free_messages(sender->type, unsent);
}

static void *send_reply(const channel_request *request, uint8_t is_closed) {
    if (is_closed) return failed_reply(request->reply, because(WORKER_CLOSED), "send: the channel is closed");
    return new_reply(request->reply, 1);
}

static void *recv_reply(const channel_request *request, message *item) {
    if (item == NULL) {
        /* No message comes any more: Ok(None), or an error when the Receiver went to another worker. */
        if (request->end->channel != NULL) return new_reply(request->reply, 1);
        return failed_reply(request->reply, because(WORKER_CLOSED), "recv: the receiver was sent to another worker");
    }
    const sigil_message_type *type = request->end->type;
    uint8_t *result = new_reply(request->reply, 1);
    result[request->reply->value_offset] = 1;
    uint8_t *slot = result + request->reply->item_offset;
    memcpy(slot, item->value, (size_t)type->ops->size);
    sigil_message_adopt(type, slot);
    free(item);
    return result;
}

static void wait_ended(sigil_wake *wake) {
    channel_wait *wait = (channel_wait *)wake;
    channel_request *request = wait->request;
    if (wait->task != NULL) {
        request->wait = NULL;
        void *reply = request->end->is_receiver ? recv_reply(request, wait->item) : send_reply(request, wait->is_closed);
        sigil_task_complete(wait->task, reply);
    }
    free_wait(wait);
}

static void drop_wait(sigil_wake *wake) {
    channel_wait *wait = (channel_wait *)wake;
    free_messages(wait->type, wait->item);
    free_wait(wait);
}

static channel_wait *new_wait(sigil_port *port, sigil_task *task, channel_request *request) {
    channel_wait *wait = allocate(sizeof(*wait));
    sigil_port_retain(port);
    wait->wake.run = wait_ended;
    wait->wake.drop = drop_wait;
    wait->port = port;
    wait->type = request->end->type;
    wait->task = task;
    wait->request = request;
    request->wait = wait;
    return wait;
}

static void start_send(sigil_task *task, void *env) {
    channel_request *request = env;
    channel *target = request->end->channel;
    message *item = request->item;
    if (target == NULL) {
        sigil_task_complete(task, send_reply(request, 1));
        return;
    }
    sigil_port *port = sigil_port_here();
    pthread_mutex_lock(&target->lock);
    uint8_t is_closed = target->is_closed;
    uint8_t waits = !is_closed && target->count >= target->capacity;
    if (waits) {
        channel_wait *wait = new_wait(port, task, request);
        wait->item = item;
        add_wait(&target->sending, wait);
    } else if (!is_closed) {
        deliver(target, item);
    }
    pthread_mutex_unlock(&target->lock);
    if (!is_closed) request->item = NULL;
    if (!waits) sigil_task_complete(task, send_reply(request, is_closed));
}

static void start_recv(sigil_task *task, void *env) {
    channel_request *request = env;
    channel *source = request->end->channel;
    if (source == NULL) {
        sigil_task_complete(task, recv_reply(request, NULL));
        return;
    }
    sigil_port *port = sigil_port_here();
    pthread_mutex_lock(&source->lock);
    message *item = take_first(source);
    /* There is room for the oldest send that waits. */
    if (item != NULL && source->sending.first != NULL && source->count < source->capacity) {
        put_last(source, source->sending.first->item);
        wake_first(&source->sending, NULL, 0);
    }
    uint8_t waits = item == NULL && !source->is_closed;
    if (waits) add_wait(&source->receiving, new_wait(port, task, request));
    pthread_mutex_unlock(&source->lock);
    if (!waits) sigil_task_complete(task, recv_reply(request, item));
}

/* A cancelled send does not happen, unless its message is already in the channel. A message that a cancelled recv
 * has not seen stays the next one. */
static void stop_request(void *env) {
    channel_request *request = env;
    channel_wait *wait = request->wait;
    channel *target = request->end->channel;
    if (wait == NULL) return;
    request->wait = NULL;
    wait->task = NULL;
    if (target == NULL) {
        /* The Receiver went to another worker after this recv got its message. The wake is on its way. */
        free_messages(request->end->type, wait->item);
        wait->item = NULL;
        return;
    }
    message *unsent = NULL;
    pthread_mutex_lock(&target->lock);
    uint8_t was_queued = wait->is_queued;
    if (was_queued) {
        remove_wait(request->end->is_receiver ? &target->receiving : &target->sending, wait);
        unsent = wait->item;
    } else if (wait->item != NULL) {
        put_first(target, wait->item);
        wait->item = NULL;
        if (target->receiving.first != NULL) wake_first(&target->receiving, take_first(target), 0);
    }
    pthread_mutex_unlock(&target->lock);
    free_messages(request->end->type, unsent);
    if (was_queued) free_wait(wait);
}

static void release_request(void *env) {
    channel_request *request = env;
    free_messages(request->end->type, request->item);
    release_end(request->end);
    free(request);
}

static sigil_task *new_request(channel_end *end, message *item, const sigil_worker_reply *reply,
                               sigil_task_native_start start) {
    channel_request *request = allocate(sizeof(*request));
    *request = (channel_request){.end = end, .reply = reply, .item = item};
    sigil_task *task = sigil_task_new_native(start, stop_request, request, release_request, release_reply);
    /* Two sends or two recvs happen in the order of the calls. */
    sigil_task_set_eager(task);
    return task;
}

/* The caller gives its references to the sender and to the value. The copy is made here, so a later change is not in
 * the message. */
sigil_task *sigil_worker_send(sigil_sender *sender, void *value, const sigil_worker_reply *reply) {
    size_t size = (size_t)sender->type->ops->size;
    message *item = allocate(sizeof(*item) + size);
    memcpy(item->value, value, size);
    sigil_transfer(sender->type, item->value);
    return new_request(sender, item, reply, start_send);
}

sigil_task *sigil_worker_recv(sigil_receiver *receiver, const sigil_worker_reply *reply) {
    retain_end(receiver);
    return new_request(receiver, NULL, reply, start_recv);
}
