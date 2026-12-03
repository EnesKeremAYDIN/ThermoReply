#ifndef THERMOREPLY_DEVICE_H
#define THERMOREPLY_DEVICE_H

#include "tl_common.h"

extern u8 thermoreply_value[20];
extern u16 thermoreply_ccc;
void thermoreply_device_init(void);
void thermoreply_device_loop(void);
void thermoreply_device_abort(void);
int thermoreply_device_busy(void);
int thermoreply_device_write(void *packet);
int thermoreply_screen_active(void);

#endif
