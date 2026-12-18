// SPDX-License-Identifier: MIT
// One model per bundle. No hooks, manager calls, registration or global symbols.
#include "../../third_party/mfxswitch/src/runtime/MFXSwitchPlugin.h"
#include "../../third_party/mfxswitch/src/common/mfxswitch_resources.h"
#include "fsr4_temporal_input.h"
#include "FSR4Packing.h"
#include <mutex>
#include <string>
#include <unistd.h>

namespace {
#ifdef FSR4_LITE_ONLY
constexpr auto &weights = MFXSwitchFSR412;
#else
constexpr auto &weights = MFXSwitchFSR411;
#endif
const MFXSwitchPluginContext *host;
fsr4_plugin::PackedModel packed[2];
NSData *initializers[2];

bool prepare(const MFXSwitchPluginContext *context) {
    const void *data[2];
    for (unsigned i = 0; i < 2; ++i) {
        const char *sha = i ? weights.ultraPerformance : weights.common;
        size_t size = 0;
        data[i] = context->weight(context->context, sha, &size);
        if (size != weights.bytes || !fsr4_plugin::matches(data[i], size, sha)) return false;
    }
    for (unsigned i = 0; i < 2; ++i) {
        if (!fsr4_plugin::Packer::pack(data[i], weights.bytes, weights.bytes == MFXSwitchFSR412.bytes, packed[i])) return false;
        initializers[i] = [NSData dataWithBytesNoCopy:const_cast<void *>(data[i]) length:weights.bytes freeWhenDone:NO];
    }
    return true;
}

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

const fsr4_plugin::PackedModel &fsr4_plugin::model(bool ultra) { return packed[ultra]; }

namespace fsr411 {
NSData *pluginInitializer(const char *digest) {
    if (!strcmp(digest, weights.common)) return initializers[0];
    if (!strcmp(digest, weights.ultraPerformance)) return initializers[1];
    return nil;
}
}

const MFXSwitchUpscalerAPI *mfxswitch_get_upscaler(uint32_t abi, const MFXSwitchPluginContext *context) {
    if (abi != MFXSWITCH_UPSCALER_ABI || !context ||
        context->structSize < MFXSWITCH_FIELD_END(MFXSwitchPluginContext, weight) ||
        !context->weight || !context->resourceDirectory || *context->resourceDirectory != '/' ||
        access((std::string(context->resourceDirectory) + "/Graphs/runtime-msl-v1").c_str(), R_OK)) return nullptr;
    // Publish only a complete pair. A failed provider lookup can be retried.
    static std::mutex lock;
    std::lock_guard<std::mutex> guard(lock);
    if (!host) {
        if (!prepare(context)) return nullptr;
        host = context;
        const std::string graphs = std::string(host->resourceDirectory) + "/Graphs";
        fsr4_live_set_resources(host->resourceDirectory, graphs.c_str());
        fsr4_live_set_lossy_grid(FSR4_PLUGIN_PROFILE == 4 || FSR4_PLUGIN_PROFILE == 7);
        fsr4_live_set_profile(FSR4_PLUGIN_PROFILE);
    }
    static const MFXSwitchUpscalerAPI api = {
        sizeof(api), MFXSWITCH_UPSCALER_ABI, FSR4_PLUGIN_ID, FSR4_PLUGIN_MODEL,
        encode, [](void *state) { delete static_cast<Stream *>(state); }
    };
    return context == host ? &api : nullptr;
}
