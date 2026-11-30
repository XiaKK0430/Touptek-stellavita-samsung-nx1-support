#ifndef CAMLIBS_PTP2_SAMSUNG_NX_PARSE_H
#define CAMLIBS_PTP2_SAMSUNG_NX_PARSE_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

typedef enum {
	SAMSUNG_NX_PAYLOAD_EMPTY = 0,
	SAMSUNG_NX_PAYLOAD_SRW_START,
	SAMSUNG_NX_PAYLOAD_JPEG,
	SAMSUNG_NX_PAYLOAD_CONTINUATION
} SamsungNXPayloadKind;

static inline int
samsung_nx_validate_uint_enum(const unsigned char *data, size_t size, uint16_t property, uint16_t datatype)
{
	size_t width = datatype == 2 ? 1 : (datatype == 4 ? 2 : (datatype == 6 ? 4 : 0));
	size_t form = 5 + 2 * width, i;
	unsigned int count;

	if (!data || !width || size < form + 3)
		return 0;
	if ((data[0] | ((uint16_t)data[1] << 8)) != property ||
	    data[2] != datatype || data[3] != 0 || data[4] > 1 || data[form] != 2)
		return 0;
	count = data[form + 1] | ((unsigned int)data[form + 2] << 8);
	if (!count || size != form + 3 + (size_t)count * width)
		return 0;
	for (i = 0; i < count; i++)
		if (!memcmp(data + form + 3 + i * width, data + 5 + width, width))
			return 1;
	return 0;
}

static inline int
samsung_nx_parse_iso_current(const unsigned char *data, size_t size, uint16_t *iso)
{
	if (!iso || !samsung_nx_validate_uint_enum(data, size, 0x500f, 4))
		return 0;
	*iso = (uint16_t)(data[7] | ((uint16_t)data[8] << 8));
	return 1;
}

static inline SamsungNXPayloadKind
samsung_nx_payload_kind(const unsigned char *data, size_t size)
{
	if (!data || size == 0)
		return SAMSUNG_NX_PAYLOAD_EMPTY;
	if (size >= 4 && data[0] == 0x4d && data[1] == 0x4d && data[2] == 0x00 && data[3] == 0x2a)
		return SAMSUNG_NX_PAYLOAD_SRW_START;
	if (size >= 2 && data[0] == 0xff && data[1] == 0xd8)
		return SAMSUNG_NX_PAYLOAD_JPEG;
	return SAMSUNG_NX_PAYLOAD_CONTINUATION;
}

static inline size_t
samsung_nx_string_size(const unsigned char *data, size_t size)
{
	size_t bytes, i;

	if (!data || !size || data[0] < 2)
		return 0;
	bytes = 1 + (size_t)data[0] * 2;
	if (bytes > size || data[bytes - 2] || data[bytes - 1])
		return 0;
	for (i = 1; i + 2 < bytes; i += 2)
		if (!data[i] && !data[i + 1])
			return 0;
	return bytes;
}

static inline int
samsung_nx_validate_imagesize_descriptor(const unsigned char *data, size_t size)
{
	size_t offset = 5, length, current_offset, current_length;
	unsigned int count, i;
	int found = 0;

	if (!data || size < offset || data[0] != 0x03 || data[1] != 0x50 ||
	    data[2] != 0xff || data[3] != 0xff || data[4] > 1)
		return 0;
	length = samsung_nx_string_size(data + offset, size - offset);
	if (!length) return 0;
	offset += length;
	current_offset = offset;
	current_length = samsung_nx_string_size(data + offset, size - offset);
	if (!current_length) return 0;
	offset += current_length;
	if (size - offset < 3 || data[offset] != 2)
		return 0;
	count = data[offset + 1] | ((unsigned int)data[offset + 2] << 8);
	offset += 3;
	for (i = 0; i < count; i++) {
		length = samsung_nx_string_size(data + offset, size - offset);
		if (!length) return 0;
		if (length == current_length && !memcmp(data + offset, data + current_offset, length))
			found = 1;
		offset += length;
	}
	return found && offset == size;
}

static inline int
samsung_nx_basename_from_camera_path(const char *camera_path, char *out, size_t out_size)
{
	const char *name;
	size_t len;

	if (!camera_path || !out || out_size == 0 || camera_path[0] == '\0')
		return 0;
	name = strrchr(camera_path, '/');
	name = name ? name + 1 : camera_path;
	len = strlen(name);
	if (len == 0 || len >= out_size)
		return 0;
	memcpy(out, name, len + 1);
	return 1;
}

#endif
