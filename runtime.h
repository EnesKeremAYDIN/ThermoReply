#ifndef THERMOREPLY_RUNTIME_H
#define THERMOREPLY_RUNTIME_H

#ifndef THERMOREPLY_SDK_TYPES
#include <stddef.h>
#endif
#include <stdint.h>

#if defined(_WIN32)
#define THERMOREPLY_API __declspec(dllexport)
#else
#define THERMOREPLY_API
#endif

/* Current exported model ABI. runtime.c checks these against the model header. */
#define THERMOREPLY_HIDDEN 80
#define THERMOREPLY_EMBEDDING 16

typedef struct {
    int16_t state[THERMOREPLY_HIDDEN];
    int16_t next_state[THERMOREPLY_HIDDEN];
    int16_t embedding[THERMOREPLY_EMBEDDING];
} ThermoReplyWorkspace;

/* Each incremental call performs at most one recurrent or output step. */
THERMOREPLY_API void thermoreply_reset(ThermoReplyWorkspace *workspace);
THERMOREPLY_API int thermoreply_consume(ThermoReplyWorkspace *workspace, uint16_t token);
THERMOREPLY_API void thermoreply_begin_answer(ThermoReplyWorkspace *workspace);
THERMOREPLY_API uint8_t thermoreply_predict(const ThermoReplyWorkspace *workspace);
THERMOREPLY_API size_t thermoreply_generate(const uint16_t *question, size_t question_length,
                                          uint8_t *answer, size_t capacity);
THERMOREPLY_API size_t thermoreply_parameter_bytes(void);
THERMOREPLY_API size_t thermoreply_tables_bytes(void);
THERMOREPLY_API size_t thermoreply_workspace_bytes(void);

#endif
