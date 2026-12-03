#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "runtime.h"
#include "artifacts/model_int8.h"

#if HIDDEN != THERMOREPLY_HIDDEN || EMBEDDING != THERMOREPLY_EMBEDDING
#error "Update runtime.h workspace ABI to match the exported model"
#endif

#define ONE (1 << ACTIVATION_BITS)
#define TABLE_SIZE (TABLE_LIMIT * TABLE_STEPS)
#define TABLE_STRIDE (ONE / TABLE_STEPS)

typedef ThermoReplyWorkspace Workspace;

static int32_t round_activation(int32_t value)
{
    uint32_t magnitude = value < 0 ? 0u - (uint32_t)value : (uint32_t)value;
    int32_t rounded = (int32_t)((magnitude + ONE / 2u) >> ACTIVATION_BITS);
    return value < 0 ? -rounded : rounded;
}

static int32_t rescale(int32_t value, int32_t scale)
{
    int64_t product = (int64_t)value * scale;
    uint64_t magnitude = (uint64_t)(product < 0 ? -product : product);
    int32_t rounded = (int32_t)((magnitude + ((uint64_t)1 << (WEIGHT_SCALE_BITS - 1)))
                                >> WEIGHT_SCALE_BITS);
    return product < 0 ? -rounded : rounded;
}

static int32_t dot(const int8_t *weights, const int16_t *values, size_t length)
{
    int32_t sum = 0;
    for (size_t index = 0; index < length; ++index) {
        sum += weights[index] * values[index];
    }
    return sum;
}

static int32_t tanh_fixed(int32_t value)
{
    int32_t magnitude = value < 0 ? -value : value;
    if (magnitude >= TABLE_LIMIT * ONE) {
        return value < 0 ? -ONE : ONE;
    }
    int32_t index = magnitude / TABLE_STRIDE;
    int32_t remainder = magnitude % TABLE_STRIDE;
    int32_t low = tanh_table[index];
    int32_t high = tanh_table[index + 1];
    int32_t interpolated = low + ((high - low) * remainder + TABLE_STRIDE / 2) / TABLE_STRIDE;
    return value < 0 ? -interpolated : interpolated;
}

static int32_t sigmoid_fixed(int32_t value)
{
    return (ONE + tanh_fixed(value / 2)) / 2;
}

static int32_t input_gate(const Workspace *workspace, size_t row)
{
    return rescale(dot(input_weights + row * EMBEDDING, workspace->embedding, EMBEDDING),
                   input_weights_scale) + input_bias[row];
}

static int32_t state_gate(const Workspace *workspace, size_t row)
{
    return rescale(dot(state_weights + row * HIDDEN, workspace->state, HIDDEN),
                   state_weights_scale) + state_bias[row];
}

static void step(Workspace *workspace, uint16_t token)
{
    for (size_t index = 0; index < EMBEDDING; ++index) {
        int32_t value = rescale(embedding_weights[token * EMBEDDING + index] * ONE,
                                embedding_weights_scale);
        if (value > INT16_MAX) {
            value = INT16_MAX;
        } else if (value < INT16_MIN) {
            value = INT16_MIN;
        }
        workspace->embedding[index] = (int16_t)value;
    }
    /* PyTorch GRU gates are ordered reset, update, candidate. */
    for (size_t index = 0; index < HIDDEN; ++index) {
        size_t update_row = index + HIDDEN;
        size_t candidate_row = update_row + HIDDEN;
        int32_t reset = sigmoid_fixed(input_gate(workspace, index)
                                      + state_gate(workspace, index));
        int32_t update = sigmoid_fixed(input_gate(workspace, update_row)
                                       + state_gate(workspace, update_row));
        int32_t recurrent = round_activation(reset * state_gate(workspace, candidate_row));
        int32_t candidate = tanh_fixed(input_gate(workspace, candidate_row) + recurrent);
        int32_t mixed = (ONE - update) * candidate + update * workspace->state[index];
        workspace->next_state[index] = (int16_t)round_activation(mixed);
    }
    memcpy(workspace->state, workspace->next_state, sizeof(workspace->state));
}

static uint8_t next_token(const Workspace *workspace)
{
    uint8_t best_token = 0;
    int32_t best_score = INT32_MIN;
    for (uint8_t token = 0; token < OUTPUT_VOCABULARY; ++token) {
        int32_t score = rescale(dot(output_weights + token * HIDDEN, workspace->state, HIDDEN),
                                output_weights_scale) + output_bias[token];
        if (score > best_score) {
            best_token = token;
            best_score = score;
        }
    }
    return best_token;
}

THERMOREPLY_API void thermoreply_reset(ThermoReplyWorkspace *workspace)
{
    memset(workspace, 0, sizeof(*workspace));
    step(workspace, BEGIN_TOKEN);
}

THERMOREPLY_API int thermoreply_consume(ThermoReplyWorkspace *workspace, uint16_t token)
{
    if (token >= VOCABULARY) {
        return 0;
    }
    step(workspace, token);
    return 1;
}

THERMOREPLY_API void thermoreply_begin_answer(ThermoReplyWorkspace *workspace)
{
    step(workspace, ANSWER_TOKEN);
}

THERMOREPLY_API uint8_t thermoreply_predict(const ThermoReplyWorkspace *workspace)
{
    return next_token(workspace);
}

THERMOREPLY_API size_t thermoreply_generate(const uint16_t *question, size_t question_length,
                                  uint8_t *answer, size_t capacity)
{
    if (!question || !answer || question_length == 0 || question_length > MAX_QUESTION) {
        return 0;
    }
    Workspace workspace = {0};
    step(&workspace, BEGIN_TOKEN);
    for (size_t index = 0; index < question_length; ++index) {
        if (question[index] >= VOCABULARY) {
            return 0;
        }
        step(&workspace, question[index]);
    }
    step(&workspace, ANSWER_TOKEN);

    size_t written = 0;
    while (written < capacity && written < MAX_ANSWER) {
        uint8_t token = next_token(&workspace);
        if (token == END_TOKEN) {
            break;
        }
        answer[written++] = token;
        if (written < capacity && written < MAX_ANSWER) {
            step(&workspace, token);
        }
    }
    return written;
}

THERMOREPLY_API size_t thermoreply_parameter_bytes(void)
{
    return sizeof(embedding_weights) + sizeof(input_weights) + sizeof(state_weights)
           + sizeof(output_weights) + sizeof(input_bias) + sizeof(state_bias)
           + sizeof(output_bias) + sizeof(embedding_weights_scale) + sizeof(input_weights_scale)
           + sizeof(state_weights_scale) + sizeof(output_weights_scale);
}

THERMOREPLY_API size_t thermoreply_tables_bytes(void)
{
    return sizeof(tanh_table);
}

THERMOREPLY_API size_t thermoreply_workspace_bytes(void)
{
    return sizeof(Workspace);
}
