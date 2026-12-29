// SPDX-License-Identifier: MIT
#import <MetalFX/MetalFX.h>
#include <dlfcn.h>
#include "MFXSwitchPlugin.h"
#include "bench_gpu.h"
#include "plugins/FSR4Packing.h"

using namespace bench;

// Compare all presets and tiers against the independent offline generators.
static void checkPacking(NSData *input, bool lite, bool ultra, bool reduced, const std::string &resources) {
    using namespace fsr4_plugin;
    PackedModel packed;
    require(!Packer::pack(input.bytes, input.length-1, lite, packed), "accepted truncated model");
    require(Packer::pack(input.bytes, input.length, lite, packed), "packing failed");
    // SHA-256 of the independent rg_heads_weights.py outputs.
    static const char *heads[2][2] = {
        {"bedf3597c90ba58e17a65ee676048de9a60183d0061d74b9a8f83ba523be8610",
         "a637699d275b74e318694435c20f9f14d4a6bfbcc9d3d9d9d6919d7416f7f030"},
        {"b1b5a7a3044c56eedaf0a1750e45648b7bf238592b405416479f31bc50371782",
         "7a9a97a2794819628881313e638d130ecfcd3a4874f4cc613c602766b116dc33"}
    };
    require(matches(&packed.heads, sizeof(packed.heads), heads[lite][ultra]), "RG coefficient mismatch");
    for (int tier : {1080, 2160, 4320}) {
        auto dir = resources + "/Models/" + (lite ? "fsr412" : "fsr411") + "_native_" +
                   std::to_string(tier) + (ultra ? "_ultraperformance" : "");
        NSData *json = [NSData dataWithContentsOfFile:ns(dir + "/fsr411_native_manifest.json")];
        if (reduced && tier == 4320) {
            require(!json, "unexpected 8K model in RG");
            continue;
        }
        require(json.length, "missing dispatch manifest");
        NSDictionary *layout = [NSJSONSerialization JSONObjectWithData:json options:0 error:nil];
        NSData *params = parameters(layout);
        require(matches(packed.native.data(), packed.native.size(), [layout[@"weights_sha256"] UTF8String]),
                "native coefficient mismatch");
        require(matches(params.bytes, params.length, [layout[@"params_sha256"] UTF8String]), "pass parameters mismatch");
        if (ultra || tier == 4320) continue;
        auto graph = resources + "/Graphs/" + (lite ? "fsr412_" : "fsr411_") +
                     std::to_string(tier) + "_di1_lm1_jm0_cs0_ae0_o1_" +
                     (lite ? "up0_pc1_v5" : "fast_pc1_ca1");
        NSData *bindings = [NSData dataWithContentsOfFile:ns(graph + "/bindings.json")];
        require(bindings.length, "missing Quality graph");
        NSDictionary *manifest = [NSJSONSerialization JSONObjectWithData:bindings options:0 error:nil];
        NSDictionary *stages = manifest[@"m5_kernels"];
        NSMutableArray *expected = [NSMutableArray arrayWithObject:@"post_wide"];
        if (lite) [expected addObjectsFromArray:@[@"pre_tile", @"pre_tile_inline"]];
        else [expected addObject:@"pre"];
        if (tier == 1080) [expected addObject:@"pre_rg"];
        if (lite || tier == 1080) [expected addObject:@"pre_depth"];
        for (NSString *stage in expected) {
            NSDictionary *entry = stages[stage];
            bool post = [stage isEqualToString:@"post_wide"];
            require([entry[post ? @"runtime_post" : @"runtime_pre"] boolValue] && !entry[@"literal_tables"],
                    "missing runtime M5 table binding");
            NSData *source = [NSData dataWithContentsOfFile:
                [ns(graph + "/m5") stringByAppendingPathComponent:entry[@"library"]]];
            require(source.length && matches(source.bytes, source.length, [entry[@"library_sha256"] UTF8String]),
                    "M5 source mismatch");
            if (!post && ![stage isEqualToString:@"pre_rg"]) {
                NSString *shader = [[NSString alloc] initWithData:source encoding:NSUTF8StringEncoding];
                require([shader containsString:@"const float2 side = 0.5f *"] == !reduced,
                        "unexpected factored history weights");
                // Nine fractional samples plus the integer-motion shortcut.
                require([shader componentsSeparatedByString:@"r_history_color.sample("].count == 11,
                        "unexpected PRE history tap count");
            }
            auto verify = [&](const auto &table) {
                return matches(table.data(), table.size(), [entry[@"literal_tables_sha256"] UTF8String]);
            };
            require(post ? (lite ? verify(packed.liteWidePost) : verify(packed.postMpp))
                         : verify(packed.preProjection), "M5 packed table mismatch");
        }
    }
}

struct Plugin {
    NSMutableDictionary *weights = [NSMutableDictionary dictionary];
    std::string resources;
    MFXSwitchPluginContext context{};
    const MFXSwitchUpscalerAPI *api;

    Plugin(NSString *name, const char *model, NSString *weightDir) {
        NSString *path = [NSString stringWithFormat:@"build/plugins/%@.mfxplugin/Contents", name];
        NSString *root = [NSFileManager.defaultManager.currentDirectoryPath stringByAppendingPathComponent:path];
        resources = [root stringByAppendingPathComponent:@"Resources"].fileSystemRepresentation;
        for (NSString *file in [NSFileManager.defaultManager enumeratorAtPath:ns(resources)])
            require(![file.pathExtension isEqual:@"bin"], "unexpected binary model resource");
        NSDictionary *info = [NSDictionary dictionaryWithContentsOfFile:[root stringByAppendingPathComponent:@"Info.plist"]];
        NSData *json = [NSData dataWithContentsOfFile:ns(resources + "/manifest.json")];
        require(info && json.length, "bundle metadata missing");
        NSDictionary *manifest = [NSJSONSerialization JSONObjectWithData:json options:0 error:nil];
        require([manifest[@"model"][@"id"] isEqual:ns(model)], "wrong manifest model");
        NSString *binary = [[root stringByAppendingPathComponent:@"MacOS"] stringByAppendingPathComponent:info[@"CFBundleExecutable"]];
        void *handle = dlopen(binary.fileSystemRepresentation, RTLD_LOCAL | RTLD_FIRST | RTLD_NOW);
        if (!handle) throw std::runtime_error(dlerror());
        auto entry = (MFXSwitchUpscalerEntry)dlsym(handle, "mfxswitch_get_upscaler");
        require(entry && !dlsym(RTLD_DEFAULT, "mfxswitch_get_upscaler"), "plugin symbol visibility");
        context = {sizeof(context), resources.c_str(), (__bridge void *)weights,
            [](void *opaque, const char *digest, size_t *size) -> const void * {
                NSData *data = ((__bridge NSDictionary *)opaque)[ns(digest)];
                *size = data.length;
                return data.bytes;
            }};
        for (NSDictionary *weight in manifest[@"weights"]) {
            require(!entry(1, &context), "accepted missing weights");
            NSData *data = [NSData dataWithContentsOfFile:[weightDir stringByAppendingPathComponent:weight[@"name"]]];
            require(data.length && data.length == [weight[@"bytes"] unsignedIntegerValue], "invalid initializer");
            checkPacking(data, [name hasPrefix:@"Lite"], [weight[@"name"] containsString:@"ultraperformance"],
                         [name hasSuffix:@"RG"], resources);
            weights[weight[@"sha256"]] = [NSMutableData dataWithLength:data.length];
            require(!entry(1, &context), "accepted corrupt weights");
            weights[weight[@"sha256"]] = data;
        }
        require(!entry(2, &context), "accepted unsupported ABI");
        api = entry(1, &context);
        require(api && api->abiVersion == 1 && api->structSize >= sizeof(*api) &&
                [info[@"CFBundleIdentifier"] isEqual:ns(api->pluginID)] && !strcmp(api->modelID, model), "invalid plugin API");
        MFXSwitchTemporalFrame empty{};
        void *state = nullptr;
        require(!api->encode(&empty, &state) && !state, "invalid frame did not fall back");
    }
};

int main(int argc, char **argv) {
    @autoreleasepool {
        try {
            bool lite = false, gpu = false, eightK = false, ultra = false, qhd = false;
            for (int i = 1; i < argc; ++i) {
                if (!strcmp(argv[i], "--lite")) lite = true;
                else if (!strcmp(argv[i], "--gpu")) gpu = true;
                else if (!strcmp(argv[i], "--8k")) eightK = true;
                else if (!strcmp(argv[i], "--1440p")) qhd = true;
                else if (!strcmp(argv[i], "--ultra")) ultra = true;
                else throw std::runtime_error("expected --lite, --gpu, --1440p, --8k or --ultra");
            }
            require(!ultra || eightK, "--ultra requires --8k");
            require(!eightK || gpu, "--8k requires --gpu");
            require(!qhd || (gpu && !eightK), "--1440p requires --gpu without --8k");
            NSString *weights = lite ? @"build/fsr412_model" : @"third_party/fsr411";
            Plugin standard(lite ? @"Lite" : @"Full", lite ? "mfx.amd.fsr.4.1.2" : "mfx.amd.fsr.4.1.1", weights);
            Plugin rg(lite ? @"LiteRG" : @"FullRG", lite ? "fsr.4.1.2.rg" : "fsr.4.1.1.rg", weights);
            printf("%s and RG plugin APIs passed\n", lite ? "Lite" : "Full");
            if (!gpu) return 0;
            id<MTLDevice> device;
            auto queue = device_queue(device, MTLGPUFamilyApple7, "Metal unavailable");
            auto d = [MTLFXTemporalScalerDescriptor new];
            d.inputWidth = eightK ? (ultra ? 2560 : 3840) : qhd ? 1706 : 1280;
            d.inputHeight = eightK ? (ultra ? 1440 : 2160) : qhd ? 960 : 720;
            d.outputWidth = eightK ? 7680 : qhd ? 2560 : 1920;
            d.outputHeight = eightK ? 4320 : qhd ? 1440 : 1080;
            d.colorTextureFormat = d.outputTextureFormat = MTLPixelFormatRGBA16Float;
            d.motionTextureFormat = MTLPixelFormatRG16Float;
            d.depthTextureFormat = MTLPixelFormatR32Float;
            auto scaler = [d newTemporalScalerWithDevice:device];
            require(scaler != nil, "no temporal scaler");
            auto in = inputs(device, d.inputWidth, d.inputHeight, 123, false);
            auto td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:d.outputTextureFormat
                         width:d.outputWidth height:d.outputHeight mipmapped:NO];
            td.storageMode = MTLStorageModePrivate;
            td.usage = scaler.outputTextureUsage | MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
            scaler.outputTexture = [device newTextureWithDescriptor:td];
            scaler.inputContentWidth = d.inputWidth; scaler.inputContentHeight = d.inputHeight;
            scaler.colorTexture = in.color; scaler.depthTexture = in.depth; scaler.motionTexture = in.motion;
            scaler.motionVectorScaleX = scaler.motionVectorScaleY = scaler.preExposure = 1;
            scaler.depthReversed = YES; scaler.reset = NO;
            auto render = [&](Plugin &plugin) {
                void *state = nullptr;
                auto draw = [&](bool reset) {
                    auto cb = [queue commandBuffer];
                    MFXSwitchTemporalFrame frame{sizeof(frame), (__bridge void *)d, (__bridge void *)scaler,
                                                (__bridge void *)cb, false, reset};
                    require(plugin.api->encode(&frame, &state) && state, "encode failed");
                    require(cb.status == MTLCommandBufferStatusNotEnqueued, "plugin submitted buffer");
                    commit_timed(cb);
                    return readback(queue, scaler.outputTexture, 8, true);
                };
                auto first = draw(true);
                require(draw(false) != first, "history missing");
                require(draw(true) == first, "reset failed");
                plugin.api->releaseState(state);
                return first;
            };
            if (eightK) {
                render(standard);
                printf("Standard 8K %s passed history and reset checks\n", ultra ? "Ultra Performance" : "normal");
            } else {
                require(render(standard) != render(rg), "Standard and RG produced identical output");
                puts("Both renderers passed history and reset checks");
            }
        } catch (const std::exception &e) {
            fprintf(stderr, "%s\n", e.what());
            return 1;
        }
    }
}
