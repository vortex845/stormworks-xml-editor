/* Linked only into the measurement library with -Wl,--wrap=calloc.
   Reject a single allocation without exhausting the host's memory. */
#include <stddef.h>

static int fail_once;
void *__real_calloc(size_t count, size_t size);

#ifdef _WIN32
__declspec(dllexport)
#endif
void fail_next_allocation(void) {
    fail_once = 1;
}

void *__wrap_calloc(size_t count, size_t size) {
    if (fail_once) {
        fail_once = 0;
        return NULL;
    }
    return __real_calloc(count, size);
}
