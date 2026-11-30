#ifndef CAMLIBS_PTP2_SAMSUNG_NX_H
#define CAMLIBS_PTP2_SAMSUNG_NX_H

#include "ptp.h"

#include <gphoto2/gphoto2-camera.h>
#include <gphoto2/gphoto2-file.h>

#include <stdint.h>

uint16_t ptp_samsung_nx_get_status(PTPParams *params, unsigned char **data, unsigned int *size);
uint16_t ptp_samsung_nx_get_liveview_image(PTPParams *params, unsigned char **data, unsigned int *size);
uint16_t ptp_samsung_nx_get_property(PTPParams *params, uint32_t prop, unsigned char **data, unsigned int *size);
uint16_t ptp_samsung_nx_set_property(PTPParams *params, uint32_t prop, unsigned char *data, unsigned int size);
uint16_t ptp_samsung_nx_set_property_u8(PTPParams *params, uint32_t prop, uint8_t value);
uint16_t ptp_samsung_nx_set_property_u16(PTPParams *params, uint32_t prop, uint16_t value);
uint16_t ptp_samsung_nx_set_property_u32(PTPParams *params, uint32_t prop, uint32_t value);
uint16_t ptp_samsung_nx_shutter(PTPParams *params, uint32_t state);
uint16_t ptp_samsung_nx_get_capture_path(PTPParams *params, unsigned char **data, unsigned int *size);
uint16_t ptp_samsung_nx_get_capture_data(PTPParams *params, unsigned char **data, unsigned int *size);
uint16_t ptp_samsung_nx_ack_capture_data(PTPParams *params);
uint16_t ptp_samsung_nx_get_iso(PTPParams *params, uint16_t *iso);
uint16_t ptp_samsung_nx_get_property_descriptor(PTPParams *params, uint16_t prop, PTPDevicePropDesc *descriptor);
uint16_t ptp_samsung_nx_set_string(PTPParams *params, uint16_t prop, const char *value);
uint16_t ptp_samsung_nx_set_iso(PTPParams *params, uint16_t iso);

int camera_samsung_nx_capture(Camera *camera, CameraCaptureType type, CameraFilePath *path, GPContext *context);
int camera_samsung_nx_capture_preview(Camera *camera, CameraFile *file, GPContext *context);
int camera_samsung_nx_bulb(Camera *camera, int enabled, GPContext *context);
int camera_samsung_nx_wait_for_event(Camera *camera, int timeout, CameraEventType *eventtype, void **eventdata, GPContext *context);

#endif
