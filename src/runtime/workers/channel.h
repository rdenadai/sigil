#ifndef SIGIL_CHANNEL_H
#define SIGIL_CHANNEL_H

/* Close every end of a channel that this worker still has. Without it, a program that ends or traps with an end in
 * a variable or in a cycle would leave the other side waiting. */
void sigil_channels_leave(void);

#endif
