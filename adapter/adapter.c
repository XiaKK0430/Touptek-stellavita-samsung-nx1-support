#include <gphoto2/gphoto2-library.h>
#include <dlfcn.h>
#include <link.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#ifndef BACKEND_PATH
#error An explicit absolute BACKEND_PATH is required
#endif
#if !defined(NX1_ONLY) || (NX1_ONLY != 0 && NX1_ONLY != 1)
#error NX1_ONLY must select exactly one adapter role
#endif
#ifndef RTLD_DEEPBIND
#error This bounded prototype requires a loader with RTLD_DEEPBIND
#endif
#ifndef RTLD_NOLOAD
#error This bounded prototype requires RTLD_NOLOAD for fail-closed first loading
#endif

#define NX1_ADAPTER_ID "nx1-private-ptp-adapter-v1"
#define DOMAIN "nx1-adapter"
#define EXPORT __attribute__((visibility("default")))

static struct {
    void *handle;
    struct link_map *map;
    CameraLibraryIdFunc id;
    CameraLibraryAbilitiesFunc abilities;
    CameraLibraryInitFunc init;
    int result;
    const char *problem;
} backend;
static pthread_once_t backend_once = PTHREAD_ONCE_INIT;

_Static_assert(sizeof(CameraLibraryIdFunc) == sizeof(void *),
               "POSIX dlsym function-pointer representation required");
_Static_assert(sizeof(CameraLibraryAbilitiesFunc) == sizeof(void *),
               "POSIX dlsym function-pointer representation required");
_Static_assert(sizeof(CameraLibraryInitFunc) == sizeof(void *),
               "POSIX dlsym function-pointer representation required");

static int error(GPContext *context, int result, const char *format, ...)
{
    char text[1024];
    va_list args;
    va_start(args, format);
    vsnprintf(text, sizeof(text), format, args);
    va_end(args);
    gp_log(GP_LOG_ERROR, DOMAIN, "%s", text);
    if (context)
        gp_context_error(context, "%s", text);
    return result < GP_OK ? result : GP_ERROR_CORRUPTED_DATA;
}

static int resolve(const char *name, void *destination, size_t size)
{
    dlerror();
    void *symbol = dlsym(backend.handle, name);
    const char *detail = dlerror();
    if (detail || !symbol)
        return error(NULL, GP_ERROR_LIBRARY, "Backend %s: missing %s: %s",
                     BACKEND_PATH, name, detail ? detail : "null symbol");
    Dl_info info = {0};
    void *origin = NULL;
    if (!dladdr1(symbol, &info, &origin, RTLD_DL_LINKMAP) || origin != backend.map) {
        backend.problem = "backend entry provenance mismatch";
        return error(NULL, GP_ERROR_LIBRARY, "Backend %s: %s provenance is %s, not the pinned backend",
                     BACKEND_PATH, name, info.dli_fname ? info.dli_fname : "unresolved");
    }
    /* POSIX permits this representation; memcpy avoids C pointer casts/aliasing. */
    memcpy(destination, &symbol, size);
    return GP_OK;
}

static int checked_backend_id(CameraText *id)
{
    memset(id, 0, sizeof(*id));
    int result = backend.id(id);
    if (result != GP_OK)
        return error(NULL, result, "Backend %s camera_id failed (%d)",
                     BACKEND_PATH, result);
    const char *end = memchr(id->text, '\0', sizeof(id->text));
    if (!end || end == id->text ||
        (size_t)(end - id->text) >= sizeof(((CameraAbilities *)0)->id))
        return error(NULL, GP_ERROR_CORRUPTED_DATA,
                     "Backend %s has an empty, unterminated or oversized ID", BACKEND_PATH);
    if (!strcmp(id->text, NX1_ADAPTER_ID))
        return error(NULL, GP_ERROR_CORRUPTED_DATA,
                     "Backend %s ID collides with the NX1 adapter", BACKEND_PATH);
    return GP_OK;
}

static void load_backend(void)
{
    backend.result = GP_ERROR_LIBRARY;
    backend.problem = "backend load or symbol validation failed";
    if (BACKEND_PATH[0] != '/') {
        error(NULL, GP_ERROR_LIBRARY, "Backend path is not absolute: %s", BACKEND_PATH);
        return;
    }
    dlerror();
    /* LAZY avoids requesting a binding-mode upgrade while checking residency. */
    void *existing = dlopen(BACKEND_PATH, RTLD_LAZY | RTLD_LOCAL | RTLD_NOLOAD);
    if (existing) {
        backend.problem = "pre-existing backend is not permitted";
        if (dlclose(existing)) {
            const char *detail = dlerror();
            error(NULL, GP_ERROR_LIBRARY, "Cannot release pre-existing backend probe %s: %s",
                  BACKEND_PATH, detail ? detail : "unspecified loader error");
        } else {
            error(NULL, GP_ERROR_LIBRARY, "Refusing pre-existing backend %s; prior bindings cannot be repaired",
                  BACKEND_PATH);
        }
        return;
    }
    dlerror();
    /*
     * The recorded fixture control has GLOB_DAT preemption with RTLD_LOCAL alone.
     * This fresh-load strategy is conditional on target scoping verification,
     * including allocator/public-API bindings. NOLOAD/open is not atomic against
     * unrelated loaders; first loading must be externally serialized.
     */
    backend.handle = dlopen(BACKEND_PATH, RTLD_NOW | RTLD_LOCAL | RTLD_DEEPBIND);
    if (!backend.handle) {
        const char *detail = dlerror();
        error(NULL, GP_ERROR_LIBRARY, "Cannot load backend %s: %s",
              BACKEND_PATH, detail ? detail : "unspecified loader error");
        return;
    }
    int result = GP_OK;
    if (dlinfo(backend.handle, RTLD_DI_LINKMAP, &backend.map) || !backend.map) {
        backend.problem = "cannot pin backend entry provenance";
        const char *detail = dlerror();
        result = error(NULL, GP_ERROR_LIBRARY, "Cannot read backend %s link map: %s",
                       BACKEND_PATH, detail ? detail : "null link map");
    }
    if (result == GP_OK)
        result = resolve("camera_id", &backend.id, sizeof(backend.id));
    if (result == GP_OK)
        result = resolve("camera_abilities", &backend.abilities, sizeof(backend.abilities));
    if (result == GP_OK)
        result = resolve("camera_init", &backend.init, sizeof(backend.init));
    if (result == GP_OK) {
        CameraText id;
        result = checked_backend_id(&id);
    }
    backend.result = result;
    if (result != GP_OK) {
        if (dlclose(backend.handle))
            error(NULL, GP_ERROR_LIBRARY, "Backend %s close failed: %s",
                  BACKEND_PATH, dlerror());
        backend.handle = NULL;
        backend.map = NULL;
        backend.id = NULL;
        backend.abilities = NULL;
        backend.init = NULL;
    }
}

static int ready(GPContext *context)
{
    int result = pthread_once(&backend_once, load_backend);
    if (result)
        return error(context, GP_ERROR_LIBRARY, "Backend initialization lock failed (%d)", result);
    if (backend.result != GP_OK && context)
        gp_context_error(context, "Camlib %s (%d): %s; see nx1-adapter log.",
                         backend.problem, backend.result, BACKEND_PATH);
    return backend.result;
}

__attribute__((destructor)) static void unload_backend(void)
{
    /* One reference per module lifetime, including enumeration-only loads. */
    if (backend.handle && dlclose(backend.handle))
        error(NULL, GP_ERROR_LIBRARY, "Backend %s close failed: %s", BACKEND_PATH, dlerror());
}

static int public_target_identity(const CameraAbilities *a)
{
    /* Samsung:NX1 is source-table spelling, not an alias at the public-API layer. */
    return !memcmp(a->model, "Samsung NX1", sizeof("Samsung NX1")) &&
           a->usb_vendor == 0x04e8 && a->usb_product == 0x140c;
}

#if !NX1_ONLY
static int encode_for_append(CameraAbilities *a)
{
    const char *end = memchr(a->model, '\0', sizeof(a->model));
    if (!end)
        return error(NULL, GP_ERROR_CORRUPTED_DATA, "Backend model is not terminated");
    char *colon = memchr(a->model, ':', (size_t)(end - a->model));
    if (!colon)
        return GP_OK;
    char *space = memchr(a->model, ' ', (size_t)(colon - a->model));
    if (!space)
        return error(NULL, GP_ERROR_CORRUPTED_DATA, "Backend model is not a public-list canonical value");
    /*
     * append replaces only the FIRST colon, not every colon. Neutralize a second
     * normalization with an earlier space: "Vendor Family:Model" is passed as
     * "Vendor:Family:Model" and published byte-for-byte as "Vendor Family:Model".
     * Never change the caller-visible model or the backend's temporary list.
     */
    *space = ':';
    return GP_OK;
}
#endif

static int enumerate_backend(CameraAbilitiesList **list, GPContext *context)
{
    *list = NULL;
    int result = gp_abilities_list_new(list);
    if (result != GP_OK)
        return error(context, result, "Cannot allocate temporary backend abilities (%d)", result);
    result = backend.abilities(*list);
    if (result != GP_OK) {
        gp_abilities_list_free(*list);
        *list = NULL;
        return error(context, result, "Backend %s camera_abilities failed (%d); nothing published",
                     BACKEND_PATH, result);
    }
    return GP_OK;
}

#if NX1_ONLY
static int select_target(CameraAbilitiesList *list, CameraAbilities *selected, GPContext *context)
{
    int count = gp_abilities_list_count(list);
    if (count < GP_OK)
        return error(context, count, "Cannot count backend abilities (%d)", count);
    int matches = 0;
    for (int i = 0; i < count; ++i) {
        CameraAbilities a;
        int result = gp_abilities_list_get_abilities(list, i, &a);
        if (result != GP_OK)
            return error(context, result, "Cannot read backend ability %d (%d)", i, result);
        if (public_target_identity(&a)) {
            ++matches;
            memcpy(selected, &a, sizeof(*selected));
        }
    }
    if (matches != 1)
        return error(context, matches ? GP_ERROR_CORRUPTED_DATA : GP_ERROR_MODEL_NOT_FOUND,
                     "Backend %s requires exactly one Samsung NX1/04e8:140c; found %d",
                     BACKEND_PATH, matches);
    const unsigned int required = GP_OPERATION_CAPTURE_IMAGE | GP_OPERATION_CAPTURE_PREVIEW;
    if (!(selected->port & GP_PORT_USB) || (selected->operations & required) != required)
        return error(context, GP_ERROR_NOT_SUPPORTED,
                     "Backend %s NX1 lacks USB, image capture or preview capability", BACKEND_PATH);
    return GP_OK;
}
#endif

EXPORT int camera_id(CameraText *id)
{
    if (!id)
        return error(NULL, GP_ERROR_BAD_PARAMETERS, "camera_id needs an output");
    int result = ready(NULL);
    if (result != GP_OK)
        return result;
    result = checked_backend_id(id);
    if (result != GP_OK)
        return result;
#if NX1_ONLY
    strcpy(id->text, NX1_ADAPTER_ID);
#endif
    return GP_OK;
}

EXPORT int camera_abilities(CameraAbilitiesList *list)
{
    if (!list)
        return error(NULL, GP_ERROR_BAD_PARAMETERS, "camera_abilities needs a list");
    int result = ready(NULL);
    if (result != GP_OK)
        return result;
    CameraAbilitiesList *temporary;
    result = enumerate_backend(&temporary, NULL);
    if (result != GP_OK)
        return result;
#if NX1_ONLY
    CameraAbilities selected;
    result = select_target(temporary, &selected, NULL);
    if (result == GP_OK)
        result = gp_abilities_list_append(list, selected);
#else
    int count = gp_abilities_list_count(temporary);
    if (count < GP_OK)
        result = count;
    /* Validate every re-encoding before publishing any stock entries. */
    for (int i = 0; result == GP_OK && i < count; ++i) {
        CameraAbilities a;
        result = gp_abilities_list_get_abilities(temporary, i, &a);
        if (result == GP_OK && !public_target_identity(&a))
            result = encode_for_append(&a);
    }
    for (int i = 0; result == GP_OK && i < count; ++i) {
        CameraAbilities a;
        result = gp_abilities_list_get_abilities(temporary, i, &a);
        if (result == GP_OK && !public_target_identity(&a)) {
            result = encode_for_append(&a);
            if (result == GP_OK)
                result = gp_abilities_list_append(list, a);
        }
    }
#endif
    gp_abilities_list_free(temporary);
    if (result != GP_OK)
        return error(NULL, result, "Ability validation/publication failed (%d) for %s",
                     result, BACKEND_PATH);
    return GP_OK;
}

EXPORT int camera_init(Camera *camera, GPContext *context)
{
    if (!camera)
        return error(context, GP_ERROR_BAD_PARAMETERS, "camera_init needs a camera");
#if NX1_ONLY
    CameraAbilities a;
    int result = gp_camera_get_abilities(camera, &a);
    if (result != GP_OK)
        return error(context, result, "Cannot read selected camera abilities (%d)", result);
    if (!public_target_identity(&a) || !(a.port & GP_PORT_USB))
        return error(context, GP_ERROR_MODEL_NOT_FOUND,
                     "NX1 adapter rejects model '%.*s', USB %04x:%04x; requires Samsung NX1/04e8:140c",
                     (int)sizeof(a.model), a.model, a.usb_vendor, a.usb_product);
    result = ready(context);
    if (result != GP_OK)
        return result;
    /* Revalidate even for direct callers that bypassed abilities enumeration. */
    CameraAbilitiesList *temporary;
    result = enumerate_backend(&temporary, context);
    if (result != GP_OK)
        return result;
    result = select_target(temporary, &a, context);
    gp_abilities_list_free(temporary);
    if (result != GP_OK)
        return result;
#else
    int result = ready(context);
    if (result != GP_OK)
        return result;
#endif
    result = backend.init(camera, context);
    if (result != GP_OK)
        return error(context, result, "Backend %s camera_init failed (%d)", BACKEND_PATH, result);
    return GP_OK;
}
