#include "config.h"
#include "samsung-nx.h"
#include "ptp-private.h"
#include "samsung-nx-parse.h"
#include "samsung-nx-srw-bounds.h"

#include <gphoto2/gphoto2-file.h>
#include <gphoto2/gphoto2-filesys.h>

#include <limits.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "libgphoto2/i18n.h"

#define SAMSUNG_NX_SET_CONTEXT(params, ctx) (((PTPData *)(params)->data)->context = (ctx))

/* 6496x4336 at 16 storage bits is about 56.3 MB, leaving about 10.8 MB
 * for metadata/previews. This is a supported per-file budget, not an EOF rule. */
#define SAMSUNG_NX_FILE_LIMIT (64u * 1024u * 1024u)
#define SAMSUNG_NX_TRANSFER_BLOCK (20u * 1024u * 1024u)

static void
samsung_nx_init_container(PTPContainer *ptp, uint16_t code, unsigned int nparam, uint32_t param1, uint32_t param2)
{
	memset(ptp, 0, sizeof(*ptp));
	ptp->Code = code;
	ptp->Nparam = nparam;
	ptp->Param1 = param1;
	ptp->Param2 = param2;
}

uint16_t
ptp_samsung_nx_get_status(PTPParams *params, unsigned char **data, unsigned int *size)
{
	PTPContainer ptp;

	samsung_nx_init_container(&ptp, PTP_OC_SAMSUNG_NX_GetStatus, 0, 0, 0);
	return ptp_transaction(params, &ptp, PTP_DP_GETDATA, 0, data, size);
}

uint16_t
ptp_samsung_nx_get_liveview_image(PTPParams *params, unsigned char **data, unsigned int *size)
{
	PTPContainer ptp;

	samsung_nx_init_container(&ptp, PTP_OC_SAMSUNG_NX_GetLiveViewImage, 1, 0, 0);
	return ptp_transaction(params, &ptp, PTP_DP_GETDATA, 0, data, size);
}

uint16_t
ptp_samsung_nx_get_property(PTPParams *params, uint32_t prop, unsigned char **data, unsigned int *size)
{
	PTPContainer ptp;

	samsung_nx_init_container(&ptp, PTP_OC_SAMSUNG_NX_GetProperty, 1, prop, 0);
	return ptp_transaction(params, &ptp, PTP_DP_GETDATA, 0, data, size);
}

uint16_t
ptp_samsung_nx_set_property(PTPParams *params, uint32_t prop, unsigned char *data, unsigned int size)
{
	PTPContainer ptp;

	if (!data && size)
		return PTP_ERROR_BADPARAM;
	samsung_nx_init_container(&ptp, PTP_OC_SAMSUNG_NX_SetProperty, 1, prop, 0);
	return ptp_transaction(params, &ptp, PTP_DP_SENDDATA, size, &data, NULL);
}

static void
samsung_nx_observe_state(PTPParams *params, const char *phase)
{
	static const uint32_t properties[] = {0xd97d, 0xd983};
	unsigned int property;

	/* Diagnostic-only reads: retain uninterpreted bytes, not a guessed
	 * firmware-ready predicate. Failures remain explicit in the log. */
	for (property = 0; property < sizeof(properties) / sizeof(properties[0]); property++) {
		unsigned char *bytes = NULL;
		unsigned int size = 0, count, i;
		char prefix[32 * 2 + 1];
		uint16_t ret = ptp_samsung_nx_get_property(params, properties[property], &bytes, &size);

		count = bytes ? (size < 32 ? size : 32) : 0;
		for (i = 0; i < count; i++)
			snprintf(prefix + i * 2, 3, "%02x", bytes[i]);
		prefix[count * 2] = '\0';
		gp_log(ret == PTP_RC_OK ? GP_LOG_DEBUG : GP_LOG_ERROR, "samsung-nx",
			"Samsung NX observation phase=%s property=0x%04x ptp=0x%04x bytes=%u buffer=%d prefix=%s",
			phase, properties[property], ret, size, bytes != NULL, prefix);
		free(bytes);
	}
}

uint16_t
ptp_samsung_nx_set_property_u8(PTPParams *params, uint32_t prop, uint8_t value)
{
	unsigned char data[1];

	data[0] = value;
	return ptp_samsung_nx_set_property(params, prop, data, sizeof(data));
}

uint16_t
ptp_samsung_nx_set_property_u16(PTPParams *params, uint32_t prop, uint16_t value)
{
	unsigned char data[2];

	htod16a(data, value);
	return ptp_samsung_nx_set_property(params, prop, data, sizeof(data));
}

uint16_t
ptp_samsung_nx_set_property_u32(PTPParams *params, uint32_t prop, uint32_t value)
{
	unsigned char data[4];

	htod32a(data, value);
	return ptp_samsung_nx_set_property(params, prop, data, sizeof(data));
}

uint16_t
ptp_samsung_nx_shutter(PTPParams *params, uint32_t state)
{
	return ptp_generic_no_data(params, PTP_OC_SAMSUNG_NX_Shutter, 1, state);
}

uint16_t
ptp_samsung_nx_get_capture_path(PTPParams *params, unsigned char **data, unsigned int *size)
{
	PTPContainer ptp;

	samsung_nx_init_container(&ptp, PTP_OC_SAMSUNG_NX_GetCapturePath, 0, 0, 0);
	return ptp_transaction(params, &ptp, PTP_DP_GETDATA, 0, data, size);
}

static uint16_t
samsung_nx_get_capture_data(PTPParams *params, uint32_t param1, uint32_t param2, unsigned char **data, unsigned int *size)
{
	PTPContainer ptp;

	samsung_nx_init_container(&ptp, PTP_OC_SAMSUNG_NX_GetCaptureData, 2, param1, param2);
	return ptp_transaction(params, &ptp, PTP_DP_GETDATA, 0, data, size);
}

uint16_t
ptp_samsung_nx_get_capture_data(PTPParams *params, unsigned char **data, unsigned int *size)
{
	return samsung_nx_get_capture_data(params, 0, 0, data, size);
}

uint16_t
ptp_samsung_nx_ack_capture_data(PTPParams *params)
{
	return ptp_generic_no_data(params, PTP_OC_SAMSUNG_NX_AckCaptureData, 0);
}

static int
samsung_nx_accept_init_result(uint16_t result)
{
	return result == PTP_RC_OK || result == PTP_RC_GeneralError;
}

static int
samsung_nx_init_remote(PTPParams *params, GPContext *context)
{
	uint16_t ret;

	ret = LOG_ON_PTP_E(ptp_samsung_nx_set_property_u8(params, PTP_DPC_SAMSUNG_NX_RemoteInit, 0x01));
	if (!samsung_nx_accept_init_result(ret)) {
		gp_context_error(context, _("Samsung NX remote init failed"));
		return translate_ptp_result(ret);
	}
	ret = LOG_ON_PTP_E(ptp_samsung_nx_set_property_u8(params, PTP_DPC_SAMSUNG_NX_RemoteControl, 0x81));
	if (!samsung_nx_accept_init_result(ret)) {
		gp_context_error(context, _("Samsung NX remote control enable failed"));
		return translate_ptp_result(ret);
	}
	return GP_OK;
}

static int
samsung_nx_append_file(Camera *camera, const char *name, const unsigned char *data, unsigned int size, const char *mime, CameraFilePath *path, GPContext *context)
{
	CameraFile *file = NULL;
	CameraFileInfo info = {0};
	int ret;

	info.file.fields = GP_FILE_INFO_SIZE | GP_FILE_INFO_TYPE | GP_FILE_INFO_MTIME;
	info.file.size = size;
	snprintf(info.file.type, sizeof(info.file.type), "%s", mime);
	info.file.mtime = time(NULL);

	ret = gp_file_new(&file);
	if (ret != GP_OK)
		return ret;
	gp_file_set_mtime(file, info.file.mtime);
	gp_file_set_mime_type(file, mime);
	ret = gp_file_append(file, (const char *)data, size);
	if (ret != GP_OK) {
		gp_file_free(file);
		return ret;
	}

	strcpy(path->folder, "/");
	if (snprintf(path->name, sizeof(path->name), "%s", name) >= (int)sizeof(path->name)) {
		gp_file_free(file);
		return GP_ERROR_BAD_PARAMETERS;
	}

	ret = gp_filesystem_append(camera->fs, path->folder, path->name, context);
	if (ret != GP_OK) {
		gp_file_free(file);
		return ret;
	}
	ret = gp_filesystem_set_file_noop(camera->fs, path->folder, path->name, GP_FILE_TYPE_NORMAL, file, context);
	if (ret != GP_OK) {
		gp_file_free(file);
		return ret;
	}
	gp_file_unref(file);
	return gp_filesystem_set_info_noop(camera->fs, path->folder, path->name, info, context);
}

static void
samsung_nx_capture_state_clear(SamsungNXCaptureState *capture)
{
	free(capture->file_data);
	memset(capture, 0, sizeof(*capture));
}

typedef struct {
	SamsungNXCaptureState *capture;
	unsigned int received;
	int result;
} SamsungNXReceive;

static uint16_t
samsung_nx_receive_bytes(PTPParams *params, void *private_data, unsigned long size, unsigned char *data)
{
	SamsungNXReceive *receive = private_data;
	SamsungNXCaptureState *capture = receive->capture;
	unsigned char *next;

	if (!size)
		return PTP_RC_OK;
	if (!data || capture->file_size > SAMSUNG_NX_FILE_LIMIT ||
	    size > SAMSUNG_NX_FILE_LIMIT - capture->file_size) {
		gp_context_error(((PTPData *)params->data)->context,
			_("Samsung NX file buffer rejected size %lu at accumulated size %u (limit %u)"),
			size, capture->file_size, SAMSUNG_NX_FILE_LIMIT);
		receive->result = GP_ERROR_CORRUPTED_DATA;
		return PTP_ERROR_BADPARAM;
	}
	next = realloc(capture->file_data, capture->file_size + size);
	if (!next) {
		receive->result = GP_ERROR_NO_MEMORY;
		return PTP_ERROR_IO;
	}
	capture->file_data = next;
	memcpy(next + capture->file_size, data, size);
	capture->file_size += size;
	receive->received += size;
	return PTP_RC_OK;
}

static uint16_t
samsung_nx_receive_capture(PTPParams *params, SamsungNXReceive *receive)
{
	PTPContainer ptp;
	PTPDataHandler handler = {NULL, samsung_nx_receive_bytes, receive};
	SamsungNXCaptureState *capture = receive->capture;

	samsung_nx_init_container(&ptp, PTP_OC_SAMSUNG_NX_GetCaptureData, 2,
		capture->request_param1, capture->request_param2);
	return ptp_transaction_new(params, &ptp, PTP_DP_GETDATA, 0, &handler);
}

static int
samsung_nx_capture_queue(Camera *camera, SamsungNXCaptureState *capture, CameraFilePath *path, int timeout, int raw_only, int *complete, GPContext *context)
{
	PTPParams *params = &camera->pl->params;
	struct timeval start = time_now();
	unsigned char *status = NULL;
	unsigned int status_size = 0;
	unsigned char *path_data = NULL;
	unsigned int path_size = 0;
	unsigned int payload_size = 0;
	PTPContainer check_event;
	uint16_t ptp_ret = PTP_RC_OK;
	const char *kind;
	int terminal;
	const char *phase = "start";
	unsigned int logged_iterations = 0;
	unsigned int logged_event_records = 0;
	int observed_state = 0;
	int log_metadata;
	char name[128] = "samsung-nx-capture.srw";
	int remaining;
	int ret = GP_OK;

	/* A transport or filesystem timeout is an error, not an empty queue. */
	*complete = 0;
	do {
		log_metadata = logged_iterations < 8;
		if (log_metadata)
			logged_iterations++;
		else if (logged_iterations == 8) {
			GP_LOG_D("Samsung NX queue metadata suppressed after 8 iterations");
			logged_iterations++;
		}
		phase = "cancel-check";
		if ((raw_only || capture->request_pending || capture->file_data) &&
		    gp_context_cancel(context) == GP_CONTEXT_FEEDBACK_CANCEL) {
			ret = GP_ERROR_CANCEL;
			goto out;
		}
		if (capture->request_pending) {
			if (log_metadata)
				GP_LOG_D("Samsung NX queue phase=pending request_param1=0x%08x request_param2=0x%08x request_type=0x%08x accumulated_file_size=%u",
					capture->request_param1, capture->request_param2, capture->request_type, capture->file_size);
			goto read_pending;
		}
		phase = "check-event";
		/* OEM 0x9002 replies have no data phase: exactly one response parameter.
		 * Observed 1 means status available; 2 means no event, NOT end of RAW. */
		samsung_nx_init_container(&check_event, PTP_OC_SAMSUNG_NX_GetLiveViewStatus,
			1, 0x00010001, 0);
		ptp_ret = LOG_ON_PTP_E(ptp_transaction(params, &check_event, PTP_DP_NODATA,
			0, NULL, NULL));
		if (log_metadata)
			GP_LOG_D("Samsung NX queue phase=check-event ptp=0x%04x Nparam=%u Param1=0x%08x response_valid=%d",
				ptp_ret, check_event.Nparam, check_event.Param1, ptp_ret == PTP_RC_OK);
		if (ptp_ret != PTP_RC_OK) {
			ret = translate_ptp_result(ptp_ret);
			goto out;
		}
		if (check_event.Nparam != 1 ||
		    (check_event.Param1 != 1 && check_event.Param1 != 2)) {
			gp_context_error(context, _("Samsung NX CheckEvent returned unexpected Nparam=%u Param1=0x%08x"),
				check_event.Nparam, check_event.Param1);
			ret = GP_ERROR_CORRUPTED_DATA;
			goto out;
		}
		if (check_event.Param1 == 2)
			goto wait;

		phase = "status";
		free(status);
		status = NULL;
		status_size = 0;
		ptp_ret = LOG_ON_PTP_E(ptp_samsung_nx_get_status(params, &status, &status_size));
		if (log_metadata) {
			char prefix[16 * 2 + 1];
			unsigned int i, count = status ? (status_size < 16 ? status_size : 16) : 0;
			for (i = 0; i < count; i++)
				snprintf(prefix + i * 2, 3, "%02x", status[i]);
			prefix[count * 2] = '\0';
			GP_LOG_D("Samsung NX queue phase=status ptp=0x%04x status_size=%u prefix=%s",
				ptp_ret, status_size, prefix);
		}
		if (ptp_ret == PTP_RC_DeviceBusy)
			goto wait;
		if (ptp_ret != PTP_RC_OK) {
			ret = translate_ptp_result(ptp_ret);
			goto out;
		}
		phase = "status-records";
		if ((status_size && !status) || status_size % 20) {
			gp_context_error(context, _("Samsung NX status has invalid record data (size %u, buffer present %d)"),
				status_size, status != NULL);
			ret = GP_ERROR_CORRUPTED_DATA;
			goto out;
		}
		{
			unsigned int offset, shown = 0, records = status_size / 20;
			uint32_t capture_param1 = 0, capture_param2 = 0;
			uint32_t capture_type = 0;
			int capture_event = 0;
			int state_event = 0;

			/* Keep exact wire parameters and the first materially equivalent
			 * type. Bytes2/3 and word4 remain uninterpreted. */
			for (offset = 0; offset < status_size; offset += 20) {
				const unsigned char *record = status + offset;
				uint16_t code = le16atoh(record);
				uint32_t detail = le32atoh(record + 8);
				if ((code == 0xc002 && (detail == 0xd97d || detail == 0xd983)) ||
				    (code == 0xc012 && (detail == 0xd95e || detail == 0xd95f || detail == 0xad)))
					state_event = 1;
				if (code == 0xc001) {
					uint32_t param1 = le32atoh(record + 8), param2 = le32atoh(record + 12);
					uint32_t type = le32atoh(record + 16);
					if (capture_event && (param1 != capture_param1 || param2 != capture_param2 ||
					    (type == 0) != (capture_type == 0))) {
						gp_context_error(context, _("Samsung NX status has conflicting capture request parameters or file types"));
						ret = GP_ERROR_CORRUPTED_DATA;
						goto out;
					}
					capture_param1 = param1;
					capture_param2 = param2;
					if (!capture_event)
						capture_type = type;
					capture_event = 1;
				}
				if (log_metadata && shown < 16 && logged_event_records < 32) {
					GP_LOG_D("Samsung NX queue phase=event-record index=%u code=0x%04x bytes2_3=0x%04x w4=0x%08x w8=0x%08x w12=0x%08x w16=0x%08x",
						offset / 20, code, le16atoh(record + 2),
						le32atoh(record + 4), le32atoh(record + 8),
						le32atoh(record + 12), le32atoh(record + 16));
					shown++;
					logged_event_records++;
				}
			}
			if (log_metadata)
				GP_LOG_D("Samsung NX queue phase=events records=%u capture_event=%u logged_records=%u omitted_records=%u request_param1=0x%08x request_param2=0x%08x request_type=0x%08x",
					records, capture_event, shown, records - shown, capture_param1, capture_param2, capture_type);
			if (state_event && !observed_state && !((PTPData *)params->data)->samsung_nx_bulb_enabled) {
				samsung_nx_observe_state(params, "state-event");
				observed_state = 1;
			}
			if (!capture_event)
				goto wait;
			/* Publish only after validating the entire, unambiguous list.
			 * GetStatus consumes the event; path readiness can arrive later. */
			capture->request_param1 = capture_param1;
			capture->request_param2 = capture_param2;
			capture->request_type = capture_type;
			capture->request_pending = 1;
		}
		free(status);
		status = NULL;

read_pending:
		phase = "destination";
		if ((!capture->file_data && capture->file_size) ||
		    (!capture->request_param1 && capture->file_data) ||
		    (capture->request_param1 && !capture->file_data) ||
		    (capture->file_data && ((capture->file_type == 0) != (capture->request_type == 0)))) {
			gp_context_error(context, _("Samsung NX capture request conflicts with the cached destination "
				"(nFilenum=0x%08x nType=0x%08x file_type=0x%08x size=%u)"),
				capture->request_param1, capture->request_type, capture->file_type, capture->file_size);
			ret = GP_ERROR_CORRUPTED_DATA;
			goto out;
		}
		phase = "path";
		free(path_data);
		path_data = NULL;
		path_size = 0;
		ptp_ret = LOG_ON_PTP_E(ptp_samsung_nx_get_capture_path(params, &path_data, &path_size));
		if (log_metadata) {
			char safe_path[97];
			unsigned int i = 0;
			if (path_data) {
				while (i < path_size && i < sizeof(safe_path) - 1 && path_data[i]) {
					unsigned char c = path_data[i];
					safe_path[i++] = (c >= 32 && c <= 126 && c != '"' && c != '\\') ? c : '?';
				}
			}
			safe_path[i] = '\0';
			GP_LOG_D("Samsung NX queue phase=path ptp=0x%04x path_size=%u path=\"%s\" truncated=%d",
				ptp_ret, path_size, safe_path, path_data && i < path_size && path_data[i] != 0);
		}
		/* These camera responses mean that a capture path is not ready yet. */
		if (ptp_ret == PTP_RC_GeneralError || ptp_ret == PTP_RC_DeviceBusy)
			goto wait;
		if (ptp_ret != PTP_RC_OK) {
			ret = translate_ptp_result(ptp_ret);
			goto out;
		}
		if (!path_size)
			goto wait;
		if (!path_data) {
			ret = GP_ERROR_CORRUPTED_DATA;
			goto out;
		}
		if (!path_data[0])
			goto wait;
		if (!capture->request_param1) {
			char camera_path[256];
			unsigned int copy = path_size < sizeof(camera_path) - 1 ? path_size : sizeof(camera_path) - 1;
			memcpy(camera_path, path_data, copy);
			camera_path[copy] = '\0';
			samsung_nx_basename_from_camera_path(camera_path, name, sizeof(name));
			snprintf(capture->name, sizeof(capture->name), "%s", name);
			capture->file_type = capture->request_type;
		}

		phase = "data";
		{
			SamsungNXReceive receive = {capture, 0, GP_OK};
			ptp_ret = LOG_ON_PTP_E(samsung_nx_receive_capture(params, &receive));
			payload_size = receive.received;
			if (receive.result != GP_OK) {
				ret = receive.result;
				goto out;
			}
		}
		if (ptp_ret != PTP_RC_OK) {
			ret = translate_ptp_result(ptp_ret);
			goto out;
		}
		if (!payload_size) {
			gp_context_error(context, _("Samsung NX capture returned an empty transaction"));
			ret = GP_ERROR_CORRUPTED_DATA;
			goto out;
		}
		kind = !capture->request_type ? "jpeg" : capture->request_param1 ? "continuation" : "srw-start";
		/* SDK per-file rule. Compare signed32 positivity portably, without
		 * implementation-defined unsigned-to-signed conversion or wire edits. */
		terminal = payload_size < SAMSUNG_NX_TRANSFER_BLOCK ||
			(capture->request_param2 > 0 && capture->request_param2 <= INT32_MAX);
		if (log_metadata)
			GP_LOG_D("Samsung NX queue phase=payload payload_size=%u kind=%s accumulated_raw_size=%u",
				payload_size, kind, capture->file_type ? capture->file_size : 0);
		phase = "ack";
		ptp_ret = LOG_ON_PTP_E(ptp_samsung_nx_ack_capture_data(params));
		if (log_metadata)
			GP_LOG_D("Samsung NX queue phase=ack ptp=0x%04x", ptp_ret);
		if (ptp_ret != PTP_RC_OK) {
			gp_context_error(context, _("Samsung NX capture data acknowledgement failed"));
			ret = translate_ptp_result(ptp_ret);
			goto out;
		}
		capture->request_pending = 0;
		capture->request_param1 = capture->request_param2 = 0;
		capture->request_type = 0;

		phase = "assemble";
		if (log_metadata)
			GP_LOG_D("Samsung NX queue phase=assemble payload_size=%u kind=%s accumulated_raw_size=%u terminal=%d",
				payload_size, kind, capture->file_type ? capture->file_size : 0, terminal);
		if (gp_context_cancel(context) == GP_CONTEXT_FEEDBACK_CANCEL) {
			ret = GP_ERROR_CANCEL;
			goto out;
		}
		if (terminal) {
			char file_name[sizeof(capture->name) + 5], *dot;
			if (capture->file_type) {
				uint64_t extent = 0;
				enum nx1_srw_bounds_status bounds;
				phase = "bounds";
				bounds = nx1_srw_check_bounds(capture->file_data, capture->file_size, &extent);
				if (log_metadata)
					GP_LOG_D("Samsung NX queue phase=bounds status=%d required_extent=%" PRIu64 " file_size=%u",
						bounds, extent, capture->file_size);
				if (bounds != NX1_SRW_BOUNDS_VALID) {
					gp_context_error(context, _("Samsung NX SRW bounds rejected status=%d required_extent=%" PRIu64 " file_size=%u"),
						bounds, extent, capture->file_size);
					ret = bounds == NX1_SRW_BOUNDS_UNSUPPORTED ? GP_ERROR_NOT_SUPPORTED : GP_ERROR_CORRUPTED_DATA;
					goto out;
				}
			} else if (samsung_nx_payload_kind(capture->file_data, capture->file_size) != SAMSUNG_NX_PAYLOAD_JPEG) {
				gp_context_error(context, _("Samsung NX JPEG destination has no JPEG header"));
				ret = GP_ERROR_CORRUPTED_DATA;
				goto out;
			}
			phase = "file-completion";
			if (raw_only && !capture->file_type) {
				samsung_nx_capture_state_clear(capture);
				continue;
			}
			snprintf(file_name, sizeof(file_name), "%s", capture->name);
			dot = strrchr(file_name, '.');
			if (!dot)
				dot = file_name + strlen(file_name);
			strcpy(dot, capture->file_type ? ".SRW" : ".JPG");
			ret = samsung_nx_append_file(camera, file_name, capture->file_data, capture->file_size,
				capture->file_type ? GP_MIME_RAW : GP_MIME_JPEG, path, context);
			*complete = ret == GP_OK;
			goto out;
		}
		continue;
wait:
		remaining = timeout - time_since(start);
		if (remaining <= 0)
			break;
		usleep((remaining < 250 ? remaining : 250) * 1000);
	} while (time_since(start) < timeout);

out:
	GP_LOG_D("Samsung NX queue phase=exit stopped_at=%s result=%d complete=%d accumulated_raw_size=%u",
		phase, ret, *complete, capture->file_type ? capture->file_size : 0);
	if (ret != GP_OK)
		gp_context_error(context, _("Samsung NX capture queue failed in %s (result %d; last PTP 0x%04x)"),
			phase, ret, ptp_ret);
	free(status);
	free(path_data);
	/* A polling deadline is not a file boundary: keep acknowledged bytes. */
	if (ret != GP_OK || *complete)
		samsung_nx_capture_state_clear(capture);
	return ret;
}

static int
samsung_nx_wait_exposure(unsigned int milliseconds, GPContext *context)
{
#ifdef CLOCK_MONOTONIC
	struct timespec start, now;
	int64_t elapsed, remaining;
	unsigned int delay;

	if (clock_gettime(CLOCK_MONOTONIC, &start) < 0) {
		gp_context_error(context, _("Could not read the Samsung NX exposure clock: %s"), strerror(errno));
		return GP_ERROR_IO;
	}
	for (;;) {
		if (gp_context_cancel(context) == GP_CONTEXT_FEEDBACK_CANCEL)
			return GP_ERROR_CANCEL;
		if (clock_gettime(CLOCK_MONOTONIC, &now) < 0) {
			gp_context_error(context, _("Could not read the Samsung NX exposure clock: %s"), strerror(errno));
			return GP_ERROR_IO;
		}
		elapsed = (int64_t)(now.tv_sec - start.tv_sec) * 1000000000 +
			now.tv_nsec - start.tv_nsec;
		remaining = (int64_t)milliseconds * 1000000 - elapsed;
		if (remaining <= 0)
			return GP_OK;
		delay = remaining > 50000000 ? 50000 : (unsigned int)((remaining + 999) / 1000);
		gp_context_idle(context);
		if (usleep(delay) < 0 && errno != EINTR) {
			gp_context_error(context, _("Samsung NX exposure wait failed: %s"), strerror(errno));
			return GP_ERROR_IO;
		}
	}
#else
	gp_context_error(context, _("Samsung NX timed exposures require a monotonic clock."));
	return GP_ERROR_NOT_SUPPORTED;
#endif
}

static uint16_t
samsung_nx_press_shutter(PTPParams *params)
{
	static const unsigned int states[] = {1, 1, 3, 1, 2};
	unsigned int i;
	uint16_t result;

	for (i = 0; i < sizeof(states) / sizeof(states[0]); i++) {
		if (states[i] == 2)
			samsung_nx_observe_state(params, "before-s2");
		result = LOG_ON_PTP_E(ptp_samsung_nx_shutter(params, states[i]));
		if (result != PTP_RC_OK)
			return result;
	}
	return PTP_RC_OK;
}

static int
samsung_nx_release_shutter(PTPParams *params, GPContext *context)
{
	uint16_t release, finish;

	release = LOG_ON_PTP_E(ptp_samsung_nx_shutter(params, 4));
	finish = LOG_ON_PTP_E(ptp_samsung_nx_shutter(params, 3));
	if (release != PTP_RC_OK || finish != PTP_RC_OK) {
		gp_context_error(context, _("Samsung NX shutter release could not be confirmed. "
			"Stop the exposure on the camera and reconnect before retrying."));
		return translate_ptp_result(release != PTP_RC_OK ? release : finish);
	}
	return GP_OK;
}

static int
samsung_nx_require_bulb_mode(PTPParams *params, GPContext *context)
{
	PTPDevicePropDesc descriptor;
	uint16_t ret;
	int is_bulb;

	ret = LOG_ON_PTP_E(ptp_samsung_nx_get_property_descriptor(params,
		PTP_DPC_SAMSUNG_NX_ShutterSpeed, &descriptor));
	if (ret != PTP_RC_OK) {
		gp_context_error(context, _("Could not verify Samsung NX Bulb mode before exposure"));
		return translate_ptp_result(ret);
	}
	is_bulb = descriptor.CurrentValue.u32 == 1;
	ptp_free_devicepropdesc(&descriptor);
	if (!is_bulb) {
		gp_context_error(context, _("Select the Samsung NX Bulb shutter setting before starting this exposure"));
		return GP_ERROR_BAD_PARAMETERS;
	}
	return GP_OK;
}

static int
samsung_nx_require_raw(PTPParams *params, GPContext *context)
{
	PTPDevicePropDesc descriptor;
	uint16_t ret;
	unsigned int quality;

	ret = LOG_ON_PTP_E(ptp_samsung_nx_get_property_descriptor(params,
		PTP_DPC_CompressionSetting, &descriptor));
	if (ret != PTP_RC_OK) {
		gp_context_error(context, _("Could not verify Samsung NX RAW image quality before exposure"));
		return translate_ptp_result(ret);
	}
	quality = descriptor.CurrentValue.u8;
	ptp_free_devicepropdesc(&descriptor);
	if (quality != 0x84) {
		gp_context_error(context, _("Samsung NX RAW-only capture requires image quality RAW (0x84); current value is 0x%02x"),
			quality);
		return GP_ERROR_BAD_PARAMETERS;
	}
	return GP_OK;
}

static int
samsung_nx_capture_ready(PTPData *data, GPContext *context)
{
	if (data->samsung_nx_capture_failed) {
		gp_context_error(context, _("A previous Samsung NX exposure did not complete. "
			"Reconnect the camera before starting another exposure."));
		return GP_ERROR_CAMERA_BUSY;
	}
	if (data->samsung_nx_bulb_enabled || data->samsung_nx_bulb_pending ||
	    data->samsung_nx_capture.file_data || data->samsung_nx_capture.request_pending) {
		gp_context_error(context, _("A Samsung NX exposure or image transfer is still pending."));
		return GP_ERROR_CAMERA_BUSY;
	}
	return GP_OK;
}

int
camera_samsung_nx_capture(Camera *camera, CameraCaptureType type, CameraFilePath *path, GPContext *context)
{
	PTPParams *params = &camera->pl->params;
	PTPData *data = params->data;
	SamsungNXCaptureState capture = {0};
	int complete;
	int ret, release_ret;

	if (type != GP_CAPTURE_IMAGE)
		return GP_ERROR_NOT_SUPPORTED;
	CR(samsung_nx_capture_ready(data, context));
	if (gp_context_cancel(context) == GP_CONTEXT_FEEDBACK_CANCEL)
		return GP_ERROR_CANCEL;
	SAMSUNG_NX_SET_CONTEXT(params, context);
	samsung_nx_observe_state(params, "before-init");
	CR(samsung_nx_init_remote(params, context));
	samsung_nx_observe_state(params, "after-init");
	if (data->samsung_nx_exposure_ms)
		CR(samsung_nx_require_bulb_mode(params, context));
	CR(samsung_nx_require_raw(params, context));
	ret = translate_ptp_result(samsung_nx_press_shutter(params));
	if (ret == GP_OK) {
		unsigned int duration = data->samsung_nx_exposure_ms;
		if (duration)
			ret = samsung_nx_wait_exposure(duration, context);
		else
			usleep(200 * 1000);
	}
	/* Even a failed press response may follow a shutter command that arrived. */
	release_ret = samsung_nx_release_shutter(params, context);
	if (release_ret != GP_OK)
		ret = release_ret;
	if (ret != GP_OK) {
		data->samsung_nx_capture_failed = 1;
		return ret;
	}
	ret = samsung_nx_capture_queue(camera, &capture, path, 15000,
		data->samsung_nx_exposure_ms != 0, &complete, context);
	samsung_nx_capture_state_clear(&capture);
	if (ret != GP_OK || !complete)
		data->samsung_nx_capture_failed = 1;
	if (ret == GP_OK && !complete && data->samsung_nx_exposure_ms)
		gp_context_error(context, _("No complete Samsung NX RAW image arrived. "
			"Reconnect the camera before retrying."));
	return (ret == GP_OK && !complete) ? GP_ERROR_TIMEOUT : ret;
}

int
camera_samsung_nx_capture_preview(Camera *camera, CameraFile *file, GPContext *context)
{
	PTPParams *params = &camera->pl->params;
	unsigned char *data = NULL;
	unsigned int size = 0;
	uint16_t ptp_ret;
	int ret;

	SAMSUNG_NX_SET_CONTEXT(params, context);
	CR(samsung_nx_init_remote(params, context));
	ptp_ret = LOG_ON_PTP_E(ptp_samsung_nx_get_liveview_image(params, &data, &size));
	if (ptp_ret != PTP_RC_OK) {
		free(data);
		return translate_ptp_result(ptp_ret);
	}
	if (samsung_nx_payload_kind(data, size) != SAMSUNG_NX_PAYLOAD_JPEG) {
		free(data);
		gp_context_error(context, _("Samsung NX live view did not return a JPEG image"));
		return GP_ERROR_CORRUPTED_DATA;
	}
	ret = gp_file_append(file, (char *)data, size);
	free(data);
	if (ret != GP_OK)
		return ret;
	gp_file_set_mime_type(file, GP_MIME_JPEG);
	gp_file_set_mtime(file, time(NULL));
	return GP_OK;
}

uint16_t
ptp_samsung_nx_get_iso(PTPParams *params, uint16_t *iso)
{
	PTPDevicePropDesc descriptor;
	uint16_t ret;

	if (!iso)
		return PTP_ERROR_BADPARAM;
	ret = ptp_samsung_nx_get_property_descriptor(params, PTP_DPC_SAMSUNG_NX_ISO, &descriptor);
	if (ret != PTP_RC_OK)
		return ret;
	*iso = descriptor.CurrentValue.u16;
	ptp_free_devicepropdesc(&descriptor);
	return PTP_RC_OK;
}

uint16_t
ptp_samsung_nx_set_iso(PTPParams *params, uint16_t iso)
{
	return ptp_samsung_nx_set_property_u16(params, PTP_DPC_SAMSUNG_NX_ISO, iso);
}

int
camera_samsung_nx_bulb(Camera *camera, int enabled, GPContext *context)
{
	PTPParams *params = &camera->pl->params;
	PTPData *data = params->data;
	int ret, release_ret;

	SAMSUNG_NX_SET_CONTEXT(params, context);
	if (enabled) {
		if (data->samsung_nx_bulb_enabled && !data->samsung_nx_capture_failed)
			return GP_OK;
		CR(samsung_nx_capture_ready(data, context));
		samsung_nx_observe_state(params, "before-init");
		CR(samsung_nx_init_remote(params, context));
		samsung_nx_observe_state(params, "after-init");
		CR(samsung_nx_require_bulb_mode(params, context));
		CR(samsung_nx_require_raw(params, context));
		ret = translate_ptp_result(samsung_nx_press_shutter(params));
		if (ret != GP_OK) {
			release_ret = samsung_nx_release_shutter(params, context);
			data->samsung_nx_bulb_enabled = release_ret != GP_OK;
			data->samsung_nx_capture_failed = 1;
			gp_context_error(context, _("Samsung NX Bulb start failed. Reconnect before retrying."));
			return release_ret != GP_OK ? release_ret : ret;
		}
		data->samsung_nx_bulb_enabled = 1;
		data->samsung_nx_bulb_pending = 1;
		return GP_OK;
	}
	/* A failed initialization must not prevent an explicit release attempt. */
	ret = samsung_nx_release_shutter(params, context);
	if (ret == GP_OK)
		data->samsung_nx_bulb_enabled = 0;
	else
		data->samsung_nx_capture_failed = 1;
	return ret;
}

int
camera_samsung_nx_wait_for_event(Camera *camera, int timeout, CameraEventType *eventtype, void **eventdata, GPContext *context)
{
	PTPData *data = camera->pl->params.data;
	SamsungNXCaptureState *capture = &data->samsung_nx_capture;
	CameraFilePath *path = NULL;
	int complete;
	int ret;

	*eventtype = GP_EVENT_TIMEOUT;
	*eventdata = NULL;
	SAMSUNG_NX_SET_CONTEXT(&camera->pl->params, context);
	path = calloc(1, sizeof(CameraFilePath));
	if (!path) {
		samsung_nx_capture_state_clear(capture);
		return GP_ERROR_NO_MEMORY;
	}
	ret = samsung_nx_capture_queue(camera, capture, path, timeout,
		data->samsung_nx_bulb_pending, &complete, context);
	if (ret != GP_OK && data->samsung_nx_bulb_pending)
		data->samsung_nx_capture_failed = 1;
	if (ret == GP_OK && complete) {
		data->samsung_nx_bulb_pending = 0;
		*eventtype = GP_EVENT_FILE_ADDED;
		*eventdata = path;
	} else {
		free(path);
	}
	return ret;
}
