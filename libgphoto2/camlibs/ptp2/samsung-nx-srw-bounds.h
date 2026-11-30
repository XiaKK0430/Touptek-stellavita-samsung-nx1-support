#ifndef SAMSUNG_NX_SRW_BOUNDS_H
#define SAMSUNG_NX_SRW_BOUNDS_H
#include <stddef.h>
#include <stdint.h>

/*
 * Necessary advertised-bounds guard, NOT a pixel decoder or proof of freshness,
 * camera-file identity, or transport completion. Caller supplies an immutable,
 * readable buffer of exactly length bytes. No prefix stripping or tail rules.
 *
 * Supported: classic II/MM TIFF; at most 32 unique IFDs, 64 entries each;
 * next/SubIFD/Exif/GPS/Interop links; typed value envelopes; JPEG 513/514 spans;
 * exactly one image-directory RAW with positive dimensions, 14 bits, Samsung
 * compression 32773, nominal SamplesPerPixel=3 (as stored by these NX1s),
 * one SHORT/LONG strip pair, RowsPerStrip >= height, and 2x2 CFA metadata.
 * RAW must follow all advertised directories/value envelopes/JPEG spans.
 * Unknown tags/types, tiles, other RAW layouts, and caps fail closed.
 *
 * MakerNote (37500) is an OPAQUE bounded UNDEFINED value, NOT recursively checked.
 * Legacy Samsung 40976 is only constrained to a pre-RAW byte anchor (no guessed
 * pointee size); 40977/41217/41218 support only the observed zero-valued forms.
 * Neither private internals nor compressed contents are validated.
 *
 * required_extent may be NULL. Otherwise it is a uint64_t high-water bound of
 * extents visited up to the first failure, NOT an expected camera-file length.
 * INCOMPLETE means an advertised range is absent; it can also be corrupt.
 * CORRUPT denotes a detected contradiction (including repeated IFD references).
 * UNSUPPORTED denotes an unhandled format/profile/layout or resource cap.
 * VALID means only that the supported advertised bounds fit this buffer.
 */
#define NX1_SRW_BOUNDS_MAX_IFDS 32u
#define NX1_SRW_BOUNDS_MAX_ENTRIES 64u

enum nx1_srw_bounds_status {
    NX1_SRW_BOUNDS_VALID = 0,
    NX1_SRW_BOUNDS_INCOMPLETE = 1,
    NX1_SRW_BOUNDS_CORRUPT = 2,
    NX1_SRW_BOUNDS_UNSUPPORTED = 3
};

struct nx1_srw_b_ifd {
    uint32_t offset;
    unsigned int role; /* 0=image, 1=Exif, 2=GPS, 3=Interop */
};

struct nx1_srw_b_context {
    const unsigned char *data;
    size_t length;
    uint64_t required;
    int little;
    enum nx1_srw_bounds_status status;
    struct nx1_srw_b_ifd ifds[NX1_SRW_BOUNDS_MAX_IFDS];
    unsigned int count, raw_count;
    uint32_t raw_offset, raw_bytes, legacy_anchor;
};

/* All callers first bound the enclosing header, IFD, or value envelope. */
static uint16_t nx1_srw_b_u16(const struct nx1_srw_b_context *c, uint64_t pos)
{
    const unsigned char *p = c->data + (size_t)pos;
    return (uint16_t)(c->little ? (uint32_t)p[0] | (uint32_t)p[1] << 8
                               : (uint32_t)p[0] << 8 | (uint32_t)p[1]);
}

static uint32_t nx1_srw_b_u32(const struct nx1_srw_b_context *c, uint64_t pos)
{
    const unsigned char *p = c->data + (size_t)pos;
    return c->little ? (uint32_t)p[0] | (uint32_t)p[1] << 8 |
                       (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24
                     : (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 |
                       (uint32_t)p[2] << 8 | (uint32_t)p[3];
}

static int nx1_srw_b_span(struct nx1_srw_b_context *c, uint64_t off, uint64_t bytes)
{
    uint64_t end;
    if (bytes > UINT64_MAX - off) {
        c->status = NX1_SRW_BOUNDS_CORRUPT;
        return 0;
    }
    end = off + bytes;
    if (end > c->required)
        c->required = end;
    if (end > (uint64_t)c->length) {
        c->status = NX1_SRW_BOUNDS_INCOMPLETE;
        return 0;
    }
    return 1;
}

static unsigned int nx1_srw_b_width(uint16_t type)
{
    switch (type) {
    case 1: case 2: case 6: case 7: return 1;
    case 3: case 8: return 2;
    case 4: case 9: case 11: case 13: return 4;
    case 5: case 10: case 12: return 8;
    default: return 0;
    }
}

static int nx1_srw_b_enqueue(struct nx1_srw_b_context *c, uint32_t off,
                            unsigned int role)
{
    unsigned int i;
    if (off < 8 || (off & 1u)) {
        c->status = NX1_SRW_BOUNDS_CORRUPT;
        return 0;
    }
    for (i = 0; i < c->count; ++i) {
        if (c->ifds[i].offset == off) {
            c->status = NX1_SRW_BOUNDS_CORRUPT;
            return 0;
        }
    }
    if (c->count == NX1_SRW_BOUNDS_MAX_IFDS) {
        c->status = NX1_SRW_BOUNDS_UNSUPPORTED;
        return 0;
    }
    c->ifds[c->count].offset = off;
    c->ifds[c->count++].role = role;
    return 1;
}

/* Explicit vocabulary: these are value envelopes, not implicit directory links. */
static int nx1_srw_b_value_tag(uint16_t tag, unsigned int role)
{
    if (role == 2 && tag <= 31)
        return 1;
    if (role == 3 && (tag == 1 || tag == 2 || (tag >= 4096 && tag <= 4098)))
        return 1;
    switch (tag) {
    case 254: case 270: case 271: case 272: case 274:
    case 282: case 283: case 296: case 305: case 306: case 315: case 531: case 700:
    case 33434: case 33437: case 34850: case 34855:
    case 36864: case 36867: case 36868:
    case 37377: case 37378: case 37379: case 37380: case 37381: case 37382:
    case 37383: case 37384: case 37385: case 37386:
    case 40960: case 40961: case 40962: case 40963:
    case 41986: case 41987: case 41988: case 41989: case 41990:
    case 41992: case 41993: case 41994: case 42034: case 42036:
        return 1;
    default: return 0;
    }
}

static enum nx1_srw_bounds_status
nx1_srw_b_directory(struct nx1_srw_b_context *c, struct nx1_srw_b_ifd dir)
{
    uint32_t v[8] = {0}, strip_counts[2] = {0}, jpeg[2] = {0};
    unsigned int mask = 0, jpeg_mask = 0, i, j, n;
    uint32_t next;
    uint64_t off = dir.offset;
    if (!nx1_srw_b_span(c, off, 2))
        return c->status;
    n = nx1_srw_b_u16(c, off);
    if (n > NX1_SRW_BOUNDS_MAX_ENTRIES)
        return NX1_SRW_BOUNDS_UNSUPPORTED;
    if (!nx1_srw_b_span(c, off, 6u + (uint64_t)n * 12u))
        return c->status;
    for (i = 0; i < n; ++i) {
        uint64_t pos = off + 2u + (uint64_t)i * 12u, data_pos, bytes;
        uint16_t tag = nx1_srw_b_u16(c, pos), type = nx1_srw_b_u16(c, pos + 2);
        uint32_t count = nx1_srw_b_u32(c, pos + 4), value;
        unsigned int width = nx1_srw_b_width(type), pointer_role = dir.role;
        int slot = -1;
        for (j = 0; j < i; ++j)
            if (tag == nx1_srw_b_u16(c, off + 2u + (uint64_t)j * 12u))
                return NX1_SRW_BOUNDS_CORRUPT;
        if (!width)
            return NX1_SRW_BOUNDS_UNSUPPORTED;
        if (!count)
            return NX1_SRW_BOUNDS_CORRUPT;
        /* uint32 count * width<=8 is widened BEFORE multiplication (also ARM32). */
        bytes = (uint64_t)count * width;
        data_pos = bytes <= 4 ? pos + 8 : nx1_srw_b_u32(c, pos + 8);
        if (data_pos < 8)
            return NX1_SRW_BOUNDS_CORRUPT;
        if (!nx1_srw_b_span(c, data_pos, bytes))
            return c->status;
        if (tag == 330 || tag == 34665 || tag == 34853 || tag == 40965) {
            if (type != 4 && type != 13)
                return NX1_SRW_BOUNDS_CORRUPT;
            if (tag != 330 && count != 1)
                return NX1_SRW_BOUNDS_CORRUPT;
            if (count > NX1_SRW_BOUNDS_MAX_IFDS)
                return NX1_SRW_BOUNDS_UNSUPPORTED;
            if (tag != 330)
                pointer_role = tag == 34665 ? 1u : tag == 34853 ? 2u : 3u;
            for (j = 0; j < count; ++j)
                if (!nx1_srw_b_enqueue(c, nx1_srw_b_u32(c, data_pos + 4u * j),
                                      pointer_role))
                    return c->status;
            continue;
        }
        if (type == 13)
            return NX1_SRW_BOUNDS_UNSUPPORTED;
        switch (tag) {
        case 256: slot = 0; break;
        case 257: slot = 1; break;
        case 258: slot = 2; break;
        case 259: slot = 3; break;
        case 273: slot = 4; break;
        case 277: slot = 5; break;
        case 278: slot = 6; break;
        case 279: slot = 7; break;
        default: break;
        }
        if (slot >= 0 || tag == 513 || tag == 514 || tag == 40976 || tag == 40977) {
            if (type != 3 && type != 4)
                return NX1_SRW_BOUNDS_CORRUPT;
            if (count != 1 && tag != 273 && tag != 279)
                return NX1_SRW_BOUNDS_CORRUPT;
            value = type == 3 ? nx1_srw_b_u16(c, data_pos) : nx1_srw_b_u32(c, data_pos);
            if (slot >= 0) {
                v[slot] = value;
                mask |= 1u << (unsigned int)slot;
                if (tag == 273 || tag == 279)
                    strip_counts[tag == 273 ? 0 : 1] = count;
            } else if (tag == 513 || tag == 514) {
                jpeg[tag == 513 ? 0 : 1] = value;
                jpeg_mask |= tag == 513 ? 1u : 2u;
            } else if (tag == 40976) {
                if (value < 8)
                    return NX1_SRW_BOUNDS_CORRUPT;
                if (value > c->legacy_anchor)
                    c->legacy_anchor = value;
            } else if (value != 0) {
                return NX1_SRW_BOUNDS_UNSUPPORTED;
            }
        } else if (tag == 33421) {
            if (type != 3 || count != 2)
                return NX1_SRW_BOUNDS_CORRUPT;
            if (nx1_srw_b_u16(c, data_pos) != 2 || nx1_srw_b_u16(c, data_pos + 2) != 2)
                return NX1_SRW_BOUNDS_UNSUPPORTED;
            mask |= 256u;
        } else if (tag == 33422) {
            if (type != 1 || count != 4)
                return NX1_SRW_BOUNDS_CORRUPT;
            mask |= 512u;
        } else if (tag == 41217 || tag == 41218) {
            if (type != 2 || count != 1 || c->data[(size_t)data_pos] != 0)
                return NX1_SRW_BOUNDS_UNSUPPORTED;
        } else if (tag == 37500) {
            if (type != 7)
                return NX1_SRW_BOUNDS_UNSUPPORTED;
        } else if (!nx1_srw_b_value_tag(tag, dir.role)) {
            return NX1_SRW_BOUNDS_UNSUPPORTED;
        }
    }
    if (jpeg_mask) {
        if (jpeg_mask != 3 || jpeg[0] < 8 || !jpeg[1])
            return NX1_SRW_BOUNDS_CORRUPT;
        if (!nx1_srw_b_span(c, jpeg[0], jpeg[1]))
            return c->status;
    }
    if (mask) {
        if (dir.role != 0)
            return NX1_SRW_BOUNDS_UNSUPPORTED;
        if (mask != 1023u || strip_counts[0] != strip_counts[1] ||
            !v[0] || !v[1] || !v[4] || !v[7] || v[6] < v[1])
            return NX1_SRW_BOUNDS_CORRUPT;
        if (v[2] != 14 || v[3] != 32773 || v[5] != 3 || strip_counts[0] != 1)
            return NX1_SRW_BOUNDS_UNSUPPORTED;
        if (++c->raw_count != 1)
            return NX1_SRW_BOUNDS_UNSUPPORTED;
        c->raw_offset = v[4];
        c->raw_bytes = v[7];
    }
    next = nx1_srw_b_u32(c, off + 2u + (uint64_t)n * 12u);
    if (next && !nx1_srw_b_enqueue(c, next, dir.role))
        return c->status;
    return NX1_SRW_BOUNDS_VALID;
}

static enum nx1_srw_bounds_status
nx1_srw_check_bounds(const unsigned char *data, size_t length, uint64_t *required_extent)
{
    struct nx1_srw_b_context c = {0};
    uint64_t metadata_end;
    unsigned int i;
    c.data = data;
    c.length = length;
    if (!data && length) {
        c.status = NX1_SRW_BOUNDS_CORRUPT;
        goto done;
    }
    if (!nx1_srw_b_span(&c, 0, 8))
        goto done;
    c.little = data[0] == 'I' && data[1] == 'I';
    if ((!c.little && !(data[0] == 'M' && data[1] == 'M')) ||
        nx1_srw_b_u16(&c, 2) != 42) {
        c.status = NX1_SRW_BOUNDS_UNSUPPORTED;
        goto done;
    }
    if (!nx1_srw_b_enqueue(&c, nx1_srw_b_u32(&c, 4), 0))
        goto done;
    for (i = 0; i < c.count; ++i) {
        c.status = nx1_srw_b_directory(&c, c.ifds[i]);
        if (c.status != NX1_SRW_BOUNDS_VALID)
            goto done;
    }
    if (c.raw_count != 1) {
        c.status = NX1_SRW_BOUNDS_UNSUPPORTED;
        goto done;
    }
    metadata_end = c.required;
    if (!nx1_srw_b_span(&c, c.raw_offset, c.raw_bytes))
        goto done;
    if (c.raw_offset < metadata_end || c.legacy_anchor >= c.raw_offset)
        c.status = NX1_SRW_BOUNDS_UNSUPPORTED;
done:
    if (required_extent)
        *required_extent = c.required;
    return c.status;
}
#endif
