// SPDX-License-Identifier: MIT
// One model per bundle. No hooks, manager calls, registration or global symbols.
#include "../../third_party/mfxswitch/src/runtime/MFXSwitchPlugin.h"
#include "../../third_party/mfxswitch/src/common/mfxswitch_resources.h"
#include "fsr4_temporal_input.h"
#include <mutex>
#include <string>
#include <unistd.h>

namespace {
const MFXSwitchPluginContext *host;
struct Stream {
    Fsr4TemporalInput input{};
    id<MTLDevice> device;
    void *owner;
    Stream(id<MTLDevice> dev, const MFXSwitchTemporalFrame &frame)
        : device(dev), owner(frame.scaler) {
        fsr4_prepare_scaler((__bridge id)owner, (__bridge id)frame.descriptor, &input);
    }
    ~Stream() { fsr4_release_live_owner((__bridge void *)device, owner); }
};

bool encode(const MFXSwitchTemporalFrame *frame, void **state) {
    if (!state || !frame || frame->structSize < MFXSWITCH_FIELD_END(MFXSwitchTemporalFrame, reset) ||
        !frame->scaler || !frame->descriptor || !frame->commandBuffer) return false;
    id<MTLFXTemporalScaler> scaler = (__bridge id)frame->scaler;
    auto device = scaler.colorTexture.device;
    if (!device) return false;
    if (!*state) *state = new Stream(device, *frame);
    auto stream = static_cast<Stream *>(*state);
    return fsr4_encode_scaler(scaler, (__bridge id)frame->commandBuffer, &stream->input, frame->reset);
}
}

namespace fsr411 {
NSData *pluginInitializer(const char *digest) {
    size_t size = 0;
    const void *data = host->weight(host->context, digest, &size);
    if (!data || size != MFXSwitchFSR411.bytes) return nil;
    return [NSData dataWithBytesNoCopy:const_cast<void *>(data) length:size freeWhenDone:NO];
}
}

const MFXSwitchUpscalerAPI *mfxswitch_get_upscaler(uint32_t abi, const MFXSwitchPluginContext *context) {
    if (abi != MFXSWITCH_UPSCALER_ABI || !context ||
        context->structSize < MFXSWITCH_FIELD_END(MFXSwitchPluginContext, weight) ||
        !context->weight || !context->resourceDirectory || *context->resourceDirectory != '/' ||
        access((std::string(context->resourceDirectory) + "/Graphs/runtime-msl-v1").c_str(), R_OK)) return nullptr;
    for (const char *sha : {MFXSwitchFSR411.common, MFXSwitchFSR411.ultraPerformance}) {
        size_t size = 0;
        if (!context->weight(context->context, sha, &size) || size != MFXSwitchFSR411.bytes) return nullptr;
    }
    static std::once_flag once;
    std::call_once(once, [context] {
        host = context;
        const std::string graphs = std::string(host->resourceDirectory) + "/Graphs";
        fsr4_live_set_resources(host->resourceDirectory, graphs.c_str());
        fsr4_live_set_lossy_grid(FSR4_PLUGIN_PROFILE == 4);
        fsr4_live_set_profile(FSR4_PLUGIN_PROFILE);
    });
    static const MFXSwitchUpscalerAPI api = {
        sizeof(api), MFXSWITCH_UPSCALER_ABI, FSR4_PLUGIN_ID, FSR4_PLUGIN_MODEL,
        encode, [](void *state) { delete static_cast<Stream *>(state); }
    };
    return context == host ? &api : nullptr;
}
