// SPDX-License-Identifier: MIT
// macOS provider ABI. Bundled runtimes own hooks. Modeless clients delegate them to the provider.
#pragma once
#include "MFXSwitchRuntime.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MFXSWITCH_PROVIDER_ABI 3u

// Set structSize to sizeof(your record). Check through the last field you
// need before reading. Treat absent optional fields as zero. Reserved bytes
// are written as zero and ignored by readers (including older senders' padding).
// Preserve all published fields and start extensions at or beyond the previous
// sizeof, never in padding. Incompatible changes require a new ABI version.
#define MFXSWITCH_FIELD_END(type, field) (offsetof(type, field) + sizeof(((type *)0)->field))

// Sized provider record. Games receive a separate MFXSwitchModel snapshot.
typedef struct MFXSwitchProviderModel {
    uint32_t structSize;
    const char * _Nonnull identifier;
    const char * _Nonnull name;
    const char * _Nullable derivedFrom;
} MFXSwitchProviderModel;

// Optional default-only route for manager modes outside the public catalog.
// Earlier runtimes treat this out-of-range value as system MetalFX.
#define MFXSWITCH_MANAGED_MODEL (UINT32_MAX - 1u)

#pragma clang assume_nonnull begin

typedef struct MFXSwitchTemporalFrame {
    uint32_t structSize;
    // Borrowed Objective-C objects. Do not retain the scaler or commit the buffer.
    void *descriptor, *scaler, *commandBuffer;
    bool metal4, reset;
    // Optional tail for a managed mode that delegates to the game's scaler.
    // Synchronous only. Call once and return true when used.
    void (* _Nullable encodeSystem)(void * _Nullable context, void *commandBuffer, bool reset);
    void * _Nullable context;
} MFXSwitchTemporalFrame;

// Optional 3x extension. Called on the presentation thread. Return 0 for
// ordinary presentation, 1 to insert a retained texture after this drawable,
// or 2 for the real frame. The runtime releases each accepted ticket once.
typedef struct MFXSwitchPresentation {
    uint32_t structSize;
    int (*onPresent)(void *device, void * _Nullable * _Nonnull texture, double *stepSeconds, uint64_t *ticket);
    void (*releaseTicket)(uint64_t ticket, int presented);
    void (*reportStall)(void *device, double seconds);
} MFXSwitchPresentation;

typedef struct MFXSwitchInterpolationFrame {
    uint32_t structSize;
    // Borrowed for this call only. Never retain the interpolator.
    void *device, *interpolator, *commandBuffer;
    bool metal4, distortion, reset, extraPresentation;
    uint8_t reserved[4];
} MFXSwitchInterpolationFrame;

typedef enum MFXSwitchInterpolationResult {
    MFXSwitchUseSystem = 0,     // invalidate provider history
    MFXSwitchGenerated = 1,     // replaces the system encode
    MFXSwitchPriming = 2        // retain history, run system with reset
} MFXSwitchInterpolationResult;

typedef struct MFXSwitchInterpolationAPI {
    uint32_t structSize;
    // Fast, thread-safe query. 1 = system, 2 = standard, 3 = extra presentation.
    uint32_t (*multiplier)(void);
    MFXSwitchInterpolationResult (*encode)(const MFXSwitchInterpolationFrame *frame, void * _Nullable * _Nonnull state);
    void (*releaseState)(void *state);
    const MFXSwitchPresentation * _Nullable presentation; // optional for 2x
    // Optional activity notification when the manager selects native MetalFX.
    void (* _Nullable observeSystem)(void);
} MFXSwitchInterpolationAPI;

// Combined denoising and upscaling. All objects are borrowed for this call.
// descriptor is a copy of MTLFXTemporalDenoisedScalerDescriptor. Read the
// current textures and transforms from the MTLFXTemporalDenoisedScalerBase.
// Never retain the scaler or commit the game's command buffer.
typedef struct MFXSwitchDenoisedFrame {
    uint32_t structSize;
    void *descriptor, *scaler, *commandBuffer;
    bool metal4, reset;
    uint8_t reserved[6];
} MFXSwitchDenoisedFrame;

typedef struct MFXSwitchDenoisingAPI {
    uint32_t structSize;
    // Write the complete output and return true, or return false before
    // encoding any work to run the original denoised scaler instead.
    bool (*encode)(const MFXSwitchDenoisedFrame *frame, void * _Nullable * _Nonnull state);
    void (*releaseState)(void *state);
} MFXSwitchDenoisingAPI;

typedef struct MFXSwitchProviderAPI {
    uint32_t structSize, abiVersion;
    // Tables, model records and strings must stay immutable for process lifetime.
    // Return NULL outside [0, modelCount). The provider owns its record layout.
    const MFXSwitchProviderModel * _Nullable (* _Nullable getModel)(uint32_t index);
    uint32_t modelCount;
    // Called on the rendering thread only while following this implementation.
    // Return a catalog index, MFXSWITCH_MANAGED_MODEL or UINT32_MAX for MetalFX.
    uint32_t (* _Nullable defaultModel)(void);
    // Each scaler starts with NULL state. False means no commands were submitted.
    // A gap or change of model releases state and forces reset on the next frame.
    bool (* _Nullable encode)(uint32_t model, const MFXSwitchTemporalFrame *frame, void * _Nullable * _Nonnull state);
    void (* _Nullable releaseState)(void *state);
    // Optional tail. Providers without ordinary upscaling leave its fields zero.
    const MFXSwitchInterpolationAPI * _Nullable interpolation;
    // Optional, independent of the ordinary upscaler model catalog.
    const MFXSwitchDenoisingAPI * _Nullable denoising;
} MFXSwitchProviderAPI;

typedef const MFXSwitchProviderAPI * _Nullable (*MFXSwitchProviderEntry)(uint32_t abi, const char * _Nullable directory);
// Implement this entry point. The provider runtime exports activation separately.
__attribute__((visibility("default")))
const MFXSwitchProviderAPI * _Nullable mfxswitch_get_provider(uint32_t abi, const char * _Nullable directory);

// Static integrations can register one table before initialization.
bool MFXSwitchRegisterBundledModels(const MFXSwitchProviderAPI *api);

#pragma clang assume_nonnull end

#ifdef __cplusplus
}
#endif
