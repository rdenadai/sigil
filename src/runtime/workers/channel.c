#include "../portability.h"
#include "channel.h"
#include "port.h"
#include "reply.h"
#include "transfer.h"

#include "../tasks/tasks.h"

#include <pthread.h>

/* Channels of std.concurrent.worker (SEP-045, SEP-070): many senders and receivers, and at most `capacity` messages
 * between them. Each message goes to one receiver, the one that waits longest.
 *
 * The channel and the messages belong to no worker. Each worker has handles of its own, whose counts only it touches. A
 * message is a value that nothing else refers to, so any thread can free it. */

enum { LARGEST_CAPACITY = 1 << 20 };

typedef struct message {
    struct message *next;
    /* Its place among all messages of the channel, for one that comes back. */
    uint64_t number;
    sigil_max_alignment value[];
} message;

/* A send or a recv that waits. The channel has a list of each, oldest first. */
typedef struct channel_wait {
    sigil_wake wake;
    struct channel_wait *previous;
    struct channel_wait *next;
    sigil_port *port;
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
    uint64_t delivered;
    message *first;
    message *last;
    wait_list sending;
    wait_list receiving;
    /* Handles in every worker, and in messages on their way. */
    uint64_t senders;
    uint64_t receivers;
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

/* Stands before the Result of a recv, which may have to give its message back. */
typedef struct received_header {
    const sigil_worker_reply *reply;
    /* The Receiver of the message, or NULL for the end of the channel. */
    channel_end *end;
    sigil_task *task;
    uint64_t number;
    /* The other results with a message that this worker holds. */
    struct received_header *previous;
    struct received_header *next;
    SIGIL_ALIGNAS(SIGIL_MAX_ALIGNMENT) uint8_t result[];
} received_header;

static SIGIL_THREAD_LOCAL received_header *held_results;

typedef struct {
    uint8_t ok;
    sigil_sender *sender;
    sigil_receiver *receiver;
    std_error error;
} channel_result;

/* The ends that this worker has. */
static SIGIL_THREAD_LOCAL channel_end *own_ends;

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

/* Before the messages that are younger. */
static void put_back(channel *target, message *item) {
    message **place = &target->first;
    while (*place != NULL && (*place)->number < item->number) place = &(*place)->next;
    item->next = *place;
    *place = item;
    if (item->next == NULL) target->last = item;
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
    item->number = target->delivered++;
    if (target->receiving.first != NULL) {
        wake_first(&target->receiving, item, 0);
    } else {
        put_last(target, item);
    }
}

/* A recv got this message, and nobody saw it: it is in the queue again, before the younger ones. */
static void give_back(channel *target, message *item) {
    put_back(target, item);
    if (target->receiving.first != NULL) wake_first(&target->receiving, take_first(target), 0);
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
    if (!end->is_receiver) {
        if (--target->senders == 0) unsent = close_channel(target);
    } else if (--target->receivers == 0) {
        dropped = target->first;
        target->first = target->last = NULL;
        target->count = 0;
        unsent = close_channel(target);
    }
    uint8_t is_last = target->senders == 0 && target->receivers == 0;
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
    if (sigil_release_tracer != NULL) return;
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
    while (own_ends != NULL) {
        channel_end *end = own_ends;
        disown(end);
        leave_channel(end);
    }
}

/* Transfer */

static channel_end *share_end(const channel_end *end) {
    channel *target = end->channel;
    if (target != NULL) {
        pthread_mutex_lock(&target->lock);
        ++*(end->is_receiver ? &target->receivers : &target->senders);
        pthread_mutex_unlock(&target->lock);
    }
    return new_end(target, end->type, end->is_receiver);
}

sigil_sender *sigil_sender_share(sigil_sender *sender) {
    return share_end(sender);
}

sigil_receiver *sigil_receiver_share(sigil_receiver *receiver) {
    return share_end(receiver);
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
    made->receivers = 1;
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

/* Without a message it is Ok(None): no message comes any more. */
static void *recv_reply(const channel_request *request, sigil_task *task, message *item) {
    const sigil_worker_reply *reply = request->reply;
    received_header *header = allocate(sizeof(*header) + (size_t)reply->ops->size);
    header->reply = reply;
    uint8_t *result = header->result;
    *result = 1;
    if (item == NULL) return result;
    header->task = task;
    header->end = request->end;
    header->number = item->number;
    header->next = held_results;
    if (held_results != NULL) held_results->previous = header;
    held_results = header;
    retain_end(header->end);
    const sigil_message_type *type = request->end->type;
    result[reply->value_offset] = 1;
    uint8_t *slot = result + reply->item_offset;
    memcpy(slot, item->value, (size_t)type->ops->size);
    sigil_message_adopt(type, slot);
    free(item);
    return result;
}

static message *new_message(const sigil_message_type *type, const void *value) {
    size_t size = (size_t)type->ops->size;
    message *item = allocate(sizeof(*item) + size);
    memcpy(item->value, value, size);
    sigil_transfer(type, item->value);
    return item;
}

/* Give the message of a recv back when the program did not see it. */
static void give_back_unseen(received_header *header) {
    channel_end *end = header->end;
    const sigil_worker_reply *reply = header->reply;
    if (end->channel == NULL || !header->result[reply->value_offset] || sigil_task_was_received(header->task)) return;
    header->result[reply->value_offset] = 0;
    message *item = new_message(end->type, header->result + reply->item_offset);
    item->number = header->number;
    pthread_mutex_lock(&end->channel->lock);
    give_back(end->channel, item);
    pthread_mutex_unlock(&end->channel->lock);
}

/* The Task that awaited a recv can be cancelled after the recv has its message and before it runs. */
static void release_received(void *value) {
    received_header *header = (received_header *)((uint8_t *)value - offsetof(received_header, result));
    channel_end *end = header->end;
    if (end != NULL) {
        if (header->previous != NULL) header->previous->next = header->next;
        else held_results = header->next;
        if (header->next != NULL) header->next->previous = header->previous;
        give_back_unseen(header);
    }
    header->reply->ops->release(value);
    free(header);
    release_end(end);
}

void sigil_channels_stop(void) {
    const sigil_port *port = sigil_port_known();
    if (port == NULL) return;
    for (channel_end *end = own_ends, *next; end != NULL; end = next) {
        pthread_mutex_lock(&end->channel->lock);
        message *unsent = drop_waits(&end->channel->sending, port, NULL);
        unsent = drop_waits(&end->channel->receiving, port, unsent);
        pthread_mutex_unlock(&end->channel->lock);
        free_messages(end->type, unsent);
        next = end->next;
    }
    for (received_header *header = held_results; header != NULL; header = header->next) give_back_unseen(header);
}

static void wait_ended(sigil_wake *wake) {
    channel_wait *wait = (channel_wait *)wake;
    channel_request *request = wait->request;
    if (wait->task != NULL) {
        request->wait = NULL;
        void *reply = request->end->is_receiver ? recv_reply(request, wait->task, wait->item)
                                                 : send_reply(request, wait->is_closed);
        sigil_task_complete(wait->task, reply);
    }
    free_wait(wait);
}

/* The worker has trapped before it saw this. Its memory is still there, and a message goes to another receiver. */
static void drop_wait(sigil_wake *wake) {
    channel_wait *wait = (channel_wait *)wake;
    if (wait->item != NULL) {
        channel *target = wait->request->end->channel;
        pthread_mutex_lock(&target->lock);
        give_back(target, wait->item);
        pthread_mutex_unlock(&target->lock);
    }
    free_wait(wait);
}

static channel_wait *new_wait(sigil_port *port, sigil_task *task, channel_request *request) {
    channel_wait *wait = allocate(sizeof(*wait));
    sigil_port_retain(port);
    wait->wake.run = wait_ended;
    wait->wake.drop = drop_wait;
    wait->port = port;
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
        sigil_task_complete(task, recv_reply(request, task, NULL));
        return;
    }
    sigil_port *port = sigil_port_here();
    pthread_mutex_lock(&source->lock);
    message *item = take_first(source);
    /* There is room for the oldest send that waits. */
    if (item != NULL && source->sending.first != NULL && source->count < source->capacity) {
        deliver(source, source->sending.first->item);
        wake_first(&source->sending, NULL, 0);
    }
    uint8_t waits = item == NULL && !source->is_closed;
    if (waits) add_wait(&source->receiving, new_wait(port, task, request));
    pthread_mutex_unlock(&source->lock);
    if (!waits) sigil_task_complete(task, recv_reply(request, task, item));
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
    message *unsent = NULL;
    pthread_mutex_lock(&target->lock);
    uint8_t was_queued = wait->is_queued;
    if (was_queued) {
        remove_wait(request->end->is_receiver ? &target->receiving : &target->sending, wait);
        unsent = wait->item;
    } else if (wait->item != NULL) {
        give_back(target, wait->item);
        wait->item = NULL;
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
                               sigil_task_native_start start, sigil_task_release_fn release_result) {
    channel_request *request = allocate(sizeof(*request));
    *request = (channel_request){.end = end, .reply = reply, .item = item};
    sigil_task *task = sigil_task_new_native(start, stop_request, request, release_request, release_result);
    /* Two sends or two recvs happen in the order of the calls. */
    sigil_task_set_eager(task);
    return task;
}

/* The caller gives its references to the sender and to the value. The copy is made here, so a later change is not in
 * the message. */
sigil_task *sigil_worker_send(sigil_sender *sender, void *value, const sigil_worker_reply *reply) {
    return new_request(sender, new_message(sender->type, value), reply, start_send, release_reply);
}

sigil_task *sigil_worker_recv(sigil_receiver *receiver, const sigil_worker_reply *reply) {
    retain_end(receiver);
    return new_request(receiver, NULL, reply, start_recv, release_received);
}
