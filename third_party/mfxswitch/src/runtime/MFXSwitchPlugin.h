// SPDX-License-Identifier: MIT
// Optional macOS provider-to-plugin interface. Games use MFXSwitchRuntime.h.
#pragma once
#include "MFXSwitchProvider.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MFXSWITCH_UPSCALER_ABI 1u

#pragma clang assume_nonnull begin

// Owned by the provider. The context, path and verified weight bytes stay
// valid for the lifetime of an accepted plugin. Never free these pointers.
typedef struct MFXSwitchPluginContext {
    uint32_t structSize;
    const char *resourceDirectory;
    void *context;
    // Lookup by lowercase SHA-256. NULL and zero bytes for an undeclared digest.
    const void * _Nullable (* _Nonnull weight)(void *context, const char *sha256, size_t *bytes);
} MFXSwitchPluginContext;

typedef struct MFXSwitchUpscalerAPI {
    uint32_t structSize, abiVersion;
    const char *pluginID;  // CFBundleIdentifier
    const char *modelID;   // manifest.model.id
    // State is private to this scaler. Return false before encoding any work
    // for system fallback. The provider releases any non-null state on failure,
    // a change of route or scaler teardown. Different scalers may run concurrently.
    bool (*encode)(const MFXSwitchTemporalFrame *frame, void * _Nullable * _Nonnull state);
    void (*releaseState)(void *state);
} MFXSwitchUpscalerAPI;

typedef const MFXSwitchUpscalerAPI * _Nullable (*MFXSwitchUpscalerEntry)(
    uint32_t abi, const MFXSwitchPluginContext *context);

// Export only this entry. Return an immutable process-lifetime table, or NULL.
// Check structSize through the last field read, as in the provider ABI.
__attribute__((visibility("default")))
const MFXSwitchUpscalerAPI * _Nullable mfxswitch_get_upscaler(
    uint32_t abi, const MFXSwitchPluginContext *context);

#pragma clang assume_nonnull end

#ifdef __cplusplus
}
#endif
