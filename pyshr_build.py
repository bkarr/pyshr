from cffi import FFI
import os
import platform

ffi = FFI()

# Build against a libshr that is not installed system-wide by pointing these
# at its include/ and lib/ directories (the lib directory is also recorded as
# the runtime search path, so the extension finds that libshr.so when loaded)
_include = os.environ.get("PYSHR_LIBSHR_INCLUDE")
_libdir = os.environ.get("PYSHR_LIBSHR_LIBDIR")

ffi.set_source("_pyshr",
    """
        #include <shared.h>
        #include <shared_q.h>
        #include <shared_map.h>
        #include <shared_skiplist.h>
        #include <time.h>
        #include <stdlib.h>
    """,
    libraries=["shr", "rt", "atomic"],
    include_dirs=[_include] if _include else [],
    library_dirs=[_libdir] if _libdir else [],
    runtime_library_dirs=[_libdir] if _libdir else [],
)

# Detect platform to conditionally define sh_vec_s struct
# On x86_64, the struct has a padding field for alignment
is_x86_64 = platform.machine() in ('x86_64', 'AMD64')

if is_x86_64:
    sh_vec_typedef = """
typedef struct sh_vec
{
    uint32_t _zeroes_;      // pad for alignment
    sh_type_e type;         // type of data in vector
    size_t len;             // length of data
    void *base;             // pointer to vector data
} sh_vec_s;
"""
else:
    sh_vec_typedef = """
typedef struct sh_vec
{
    sh_type_e type;         // type of data in vector
    size_t len;             // length of data
    void *base;             // pointer to vector data
} sh_vec_s;
"""

ffi.cdef("""

void *malloc(size_t size);
void free(void *ptr);

typedef int... time_t;
struct timespec {
    time_t tv_sec;
    long tv_nsec;
};

typedef enum
{
    SH_OK,                  // success
    SH_RETRY,               // retry previous
    SH_ERR_EMPTY,           // no items available
    SH_ERR_LIMIT,           // depth limit reached
    SH_ERR_ARG,             // invalid argument
    SH_ERR_NOMEM,           // not enough memory to satisfy request
    SH_ERR_ACCESS,          // permission error
    SH_ERR_EXIST,           // existence error
    SH_ERR_STATE,           // invalid state
    SH_ERR_PATH,            // problem with path name
    SH_ERR_NOSUPPORT,       // required operation not supported
    SH_ERR_SYS,             // system error
    SH_ERR_CONFLICT,        // update conflict
    SH_ERR_NO_MATCH,        // no match found for key
    SH_ERR_BOUNDS,          // exceeds data bounds
    SH_ERR_MAX
} sh_status_e;

typedef struct shr_q shr_q_s;

typedef enum
{
    SQ_EVNT_ALL = 0,        // not an event, used to simplify subscription
    SQ_EVNT_NONE = 0,       // non-event
    SQ_EVNT_INIT,           // first item added to queue
    SQ_EVNT_LIMIT,          // queue limit reached
    SQ_EVNT_TIME,           // max time limit reached
    SQ_EVNT_LEVEL,          // depth level reached
    SQ_EVNT_EMPTY,          // last item on queue removed
    SQ_EVNT_NONEMPTY        // item added to empty queue
} sq_event_e;

typedef enum
{
    SQ_IMMUTABLE = 0,       // queue instance unable to modify queue contents
    SQ_READ_ONLY,           // queue instance able to remove items from queue
    SQ_WRITE_ONLY,          // queue instance able to add items to queue
    SQ_READWRITE            // queue instance can add/remove items
} sq_mode_e;

typedef enum
{
    SH_TUPLE_T = 0,         // tuple of multiple types
    SH_OBJ_T,               // unspecified byte object
    SH_INTEGER_T,           // integer data type determined by length
    SH_FLOAT_T,             // floating point type determined by length
    SH_ASCII_T,             // ascii string (char values 0-127)
    SH_UTF8_T,              // utf-8 string
    SH_DICT_T,              // key/value pairs
    SH_JSON_T,              // json string
    SH_XML_T,               // xml string
} sh_type_e;
""" + sh_vec_typedef + """

typedef struct  sq_item
{
    sh_status_e status;         // returned status
    sh_type_e type;             // data type
    size_t length;              // length of data being returned
     void *value;               // pointer to data value being returned
    struct timespec *timestamp; // pointer to timestamp of add to queue
    void *buffer;               // pointer to data buffer
    size_t buf_size;            // size of buffer
    int vcount;                 // vector count
    sh_vec_s *vector;           // array of vector fields
} sq_item_s;

extern sh_status_e shr_q_create(
    shr_q_s **q,            // address of q struct pointer -- not NULL
    char const * const name,// name of q as a null terminated string -- not NULL
    unsigned int max_depth, // max depth allowed at which add of item is blocked
    sq_mode_e mode          // read/write mode
);


extern sh_status_e shr_q_open(
    shr_q_s **q,            // address of q struct pointer -- not NULL
    char const * const name,// name of q as a null terminated string -- not NULL
    sq_mode_e mode          // read/write mode
);


extern sh_status_e shr_q_close(
    shr_q_s **q         // address of q struct pointer -- not NULL
);


extern sh_status_e shr_q_destroy(
    shr_q_s **q         // address of q struct pointer -- not NULL
);


extern sh_status_e shr_q_monitor(
    shr_q_s *q,         // pointer to queue struct
    int signal          // signal to use for event notification
);


extern sh_status_e shr_q_listen(
    shr_q_s *q,         // pointer to queue struct
    int signal          // signal to use for item arrival notification
);


extern sh_status_e shr_q_call(
    shr_q_s *q,         // pointer to queue struct
    int signal          // signal to use for queue empty notification
);


extern sh_status_e shr_q_add(
    shr_q_s *q,         // pointer to queue struct -- not NULL
    void *value,        // pointer to item -- not NULL
    size_t length       // length of item -- greater than 0
);


extern sh_status_e shr_q_add_wait(
    shr_q_s *q,         // pointer to queue struct -- not NULL
    void *value,        // pointer to item -- not NULL
    size_t length       // length of item -- greater than 0
);


extern sh_status_e shr_q_add_timedwait(
    shr_q_s *q,         // pointer to queue struct -- not NULL
    void *value,        // pointer to item -- not NULL
    size_t length,      // length of item -- greater than 0
    struct timespec *timeout    // timeout value -- not NULL
);


extern sh_status_e shr_q_addv(
    shr_q_s *q,         // pointer to queue struct -- not NULL
    sh_vec_s *vector,   // pointer to vector of items -- not NULL
    int vcnt,           // count of vector array -- must be >= 1
    sh_type_e repr      // type represented by vector
);


extern sh_status_e shr_q_addv_wait(
    shr_q_s *q,         // pointer to queue struct -- not NULL
    sh_vec_s *vector,   // pointer to vector of items -- not NULL
    int vcnt,           // count of vector array -- must be >= 1
    sh_type_e repr      // type represented by vector
);


extern sh_status_e shr_q_addv_timedwait(
    shr_q_s *q,         // pointer to queue struct -- not NULL
    sh_vec_s *vector,   // pointer to vector of items -- not NULL
    int vcnt,           // count of vector array -- must be >= 1
    sh_type_e repr,             // type represented by vector
    struct timespec *timeout    // timeout value -- not NULL
);


extern sq_item_s shr_q_remove(
    shr_q_s *q,         // pointer to queue structure -- not NULL
    void **buffer,      // address of buffer pointer -- not NULL
    size_t *buff_size   // pointer to size of buffer -- not NULL
);


extern sq_item_s shr_q_remove_wait(
    shr_q_s *q,             // pointer to queue struct -- not NULL
    void **buffer,          // address of buffer pointer -- not NULL
    size_t *buff_size       // pointer to size of buffer -- not NULL
);


extern sq_item_s shr_q_remove_timedwait(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    void **buffer,              // address of buffer pointer -- not NULL
    size_t *buff_size,          // pointer to size of buffer -- not NULL
    struct timespec *timeout    // timeout value -- not NULL
);


extern sq_event_e shr_q_event(
    shr_q_s *q                  // pointer to queue struct -- not NULL
);


extern sq_event_e shr_q_event_timedwait(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    struct timespec *timeout    // timeout value -- not NULL
);


extern char *shr_explain(
    sh_status_e status          // status code
);


extern bool shr_q_exceeds_idle_time(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    time_t lim_secs,            // time limit in seconds
    long lim_nsecs              // time limit in nanoseconds
);


extern long shr_q_count(
    shr_q_s *q                  // pointer to queue struct -- not NULL
);


extern size_t shr_q_buffer(
    shr_q_s *q                  // pointer to queue struct -- not NULL
);


extern sh_status_e shr_q_level(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    int level                   // level at which to generate level event
);


extern sh_status_e shr_q_timelimit(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    time_t seconds,             // number of seconds till event
    long nanoseconds            // number of nanoseconds till event
);


extern sh_status_e shr_q_clean(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    struct timespec *timelimit  // timelimit value -- not NULL
);



extern sh_status_e shr_q_last_empty(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    struct timespec *timestamp  // timestamp pointer -- not NULL
);


extern sh_status_e shr_q_head(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    struct timespec *added,     // set to the time the item was added -- not NULL
    long *id                    // set to the unique id of the item, or NULL
);


extern sh_status_e shr_q_discard(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    bool flag                   // true will cause items to be discarded
);


extern bool shr_q_will_discard(
    shr_q_s *q                  // pointer to queue struct -- not NULL
);


extern sh_status_e shr_q_limit_lifo(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    bool flag                   // true will turn on adaptive LIFO behavior
);


extern bool shr_q_will_lifo(
    shr_q_s *q                  // pointer to queue struct -- not NULL
);


extern sh_status_e shr_q_subscribe(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    sq_event_e event            // event to enable
);


extern sh_status_e shr_q_unsubscribe(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    sq_event_e event            // event to disable
);


extern bool shr_q_is_subscribed(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    sq_event_e event            // event to disable
);


extern sh_status_e shr_q_prod(
    shr_q_s *q                  // pointer to queue struct -- not NULL
);


extern long shr_q_call_count(
    shr_q_s *q                  // pointer to queue struct -- not NULL
);


extern sh_status_e shr_q_target_delay(
    shr_q_s *q,                 // pointer to queue struct -- not NULL
    time_t seconds,             // delay number of seconds
    long nanoseconds            // delay number of nanoseconds
);


extern bool shr_q_is_valid(
    char const * const name // name of q as a null terminated string -- not NULL
);

typedef struct shr_map shr_map_s;

typedef struct  sm_item
{
    sh_status_e status;         // returned status
    long token;                 // state token
    sh_type_e type;             // data type
    size_t vlength;             // length of data being returned
    void *value;                // pointer to data value being returned
    void *buffer;               // pointer to data buffer
    size_t buf_size;            // size of buffer
    int vcount;                 // vector count
    sh_vec_s *vector;           // array of vectors
    void *key;                  // shr_map_scan: pointer to key, in the buffer
    size_t klength;             // shr_map_scan: length of key
} sm_item_s;

#define SM_SCAN_KEYS_ONLY 1

typedef enum
{
    SM_EVICT_WHEN_FULL = 0,
    SM_FAIL_WHEN_FULL
} sm_full_e;

typedef enum
{
    SM_READ_WRITE = 0,
    SM_READ_ONLY
} sm_open_e;

extern long shr_map_count(shr_map_s *map);
extern sh_status_e shr_map_create(shr_map_s **map, char const * const name,
                                  size_t max_size);
extern sh_status_e shr_map_create_mode(shr_map_s **map, char const * const name,
                                       size_t max_size, sm_full_e when_full);
extern sm_full_e shr_map_when_full(shr_map_s *map);
extern sh_status_e shr_map_open(shr_map_s **map, char const * const name);
extern sh_status_e shr_map_open_mode(shr_map_s **map, char const * const name,
                                     sm_open_e mode);
extern bool shr_map_is_read_only(shr_map_s *map);
extern sh_status_e shr_map_close(shr_map_s **map);
extern sh_status_e shr_map_destroy(shr_map_s **map);
extern bool shr_map_is_valid(char const * const name);

extern sm_item_s shr_map_add(shr_map_s *map, uint8_t *key, size_t klength,
                             void *value, size_t vlength,
                             void **buffer, size_t *buff_size);
extern sm_item_s shr_map_addv(shr_map_s *map, uint8_t *key, size_t klength,
                              sh_vec_s *vector, int vcnt, sh_type_e repr,
                              void **buffer, size_t *buff_size);
extern sm_item_s shr_map_put(shr_map_s *map, uint8_t *key, size_t klength,
                             void *value, size_t vlength,
                             void **buffer, size_t *buff_size);
extern sm_item_s shr_map_putv(shr_map_s *map, uint8_t *key, size_t klength,
                              sh_vec_s *vector, int vcnt, sh_type_e repr,
                              void **buffer, size_t *buff_size);
extern sm_item_s shr_map_update(shr_map_s *map, uint8_t *key, size_t klength,
                                void *value, size_t vlength,
                                void **buffer, size_t *buff_size, long token);
extern sm_item_s shr_map_updatev(shr_map_s *map, uint8_t *key, size_t klength,
                                 sh_vec_s *vector, int vcnt, sh_type_e repr,
                                 void **buffer, size_t *buff_size, long token);
extern sm_item_s shr_map_get(shr_map_s *map, uint8_t *key, size_t klength,
                             void **buffer, size_t *buff_size);
extern sm_item_s shr_map_get_select(shr_map_s *map, uint8_t *key, size_t klength,
                                    int field, size_t offset, size_t length,
                                    void **buffer, size_t *buff_size);
extern sm_item_s shr_map_get_attr(shr_map_s *map, uint8_t *key, size_t klength,
                                  void **buffer, size_t *buff_size);
extern sm_item_s shr_map_remove(shr_map_s *map, uint8_t *key, size_t klength,
                                void **buffer, size_t *buff_size);
extern sm_item_s shr_map_delete(shr_map_s *map, uint8_t *key, size_t klength,
                                void **buffer, size_t *buff_size, long token);
extern sm_item_s shr_map_scan(shr_map_s *map, uint64_t *cursor,
                              uint8_t *prefix, size_t plength, long after_token,
                              int flags, void **buffer, size_t *buff_size);
extern long shr_map_changes(shr_map_s *map);
extern long shr_map_mark(shr_map_s *map);
extern sh_status_e shr_map_wait(shr_map_s *map, long seen,
                                struct timespec *timeout);
extern sh_status_e shr_map_wake(shr_map_s *map);

typedef struct shr_sl shr_sl_s;

typedef struct  sl_item
{
    sh_status_e status;         // returned status
    long token;                 // state token of the value returned
    size_t vlength;             // length of data being returned
    void *value;                // pointer to data value being returned
    void *key;                  // shr_sl_next, shr_sl_pop: pointer to key, in the buffer
    size_t klength;             // shr_sl_next, shr_sl_pop: length of key
    void *buffer;               // pointer to data buffer
    size_t buf_size;            // size of buffer
} sl_item_s;

#define SL_INCLUSIVE 1
#define SL_KEYS_ONLY 2

typedef enum
{
    SL_FAIL_WHEN_FULL = 0,
    SL_EVICT_LOW,
    SL_EVICT_HIGH
} sl_full_e;

typedef enum
{
    SL_LOW = 0,
    SL_HIGH
} sl_end_e;

typedef enum
{
    SL_READ_WRITE = 0,
    SL_READ_ONLY
} sl_open_e;

extern sh_status_e shr_sl_create(shr_sl_s **sl, char const * const name,
                                 size_t max_size, sl_full_e when_full);
extern sl_full_e shr_sl_when_full(shr_sl_s *sl);
extern sh_status_e shr_sl_destroy(shr_sl_s **sl);
extern sh_status_e shr_sl_open(shr_sl_s **sl, char const * const name);
extern sh_status_e shr_sl_open_mode(shr_sl_s **sl, char const * const name,
                                    sl_open_e mode);
extern bool shr_sl_is_read_only(shr_sl_s *sl);
extern sh_status_e shr_sl_close(shr_sl_s **sl);
extern sh_status_e shr_sl_add(shr_sl_s *sl, uint8_t *key, size_t klength,
                              void *value, size_t vlength);
extern sl_item_s shr_sl_put(shr_sl_s *sl, uint8_t *key, size_t klength,
                            void *value, size_t vlength,
                            void **buffer, size_t *buff_size);
extern sl_item_s shr_sl_get(shr_sl_s *sl, uint8_t *key, size_t klength,
                            void **buffer, size_t *buff_size);
extern sl_item_s shr_sl_remove(shr_sl_s *sl, uint8_t *key, size_t klength,
                               void **buffer, size_t *buff_size);
extern sl_item_s shr_sl_next(shr_sl_s *sl, uint8_t *key, size_t klength,
                             int flags, void **buffer, size_t *buff_size);
extern sl_item_s shr_sl_pop(shr_sl_s *sl, sl_end_e end,
                            void **buffer, size_t *buff_size);
extern long shr_sl_count(shr_sl_s *sl);
extern bool shr_sl_is_valid(char const * const name);
""")

if __name__ == "__main__":
    ffi.compile()
