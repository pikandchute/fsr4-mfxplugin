// SPDX-License-Identifier: MIT
#import <Metal/Metal.h>
#include "fsr4_live.h"
#include <mutex>
#include <cstdio>
#include <cstdlib>
#include <string>

extern "C" int fsr411_encode_live_frame(const Fsr4LiveFrameV2 *);
extern "C" void fsr411_invalidate_owner(void *, void *);
extern "C" void fsr411_release_owner(void *, void *);
extern "C" int fsr412_encode_live_frame(const Fsr4LiveFrameV2 *);
extern "C" void fsr412_invalidate_owner(void *, void *);
extern "C" void fsr412_release_owner(void *, void *);

static std::mutex g_status_mu;
static Fsr4LiveStatus g_status{};

extern "C" void fsr4_live_get_status(Fsr4LiveStatus *out) {
    if (!out) return;
    std::lock_guard<std::mutex> lk(g_status_mu);
    *out = g_status;
}

extern "C" void fsr4_live_set_status(const Fsr4LiveStatus *status) {
    if (!status) return;
    {
        std::lock_guard<std::mutex> lk(g_status_mu);
        g_status = *status;
        g_status.reason[sizeof(g_status.reason) - 1] = 0;
        g_status.preset[sizeof(g_status.preset) - 1] = 0;
        g_status.model[sizeof(g_status.model) - 1] = 0;
        g_status.variant[sizeof(g_status.variant) - 1] = 0;
    }
}

extern "C" void fsr4_live_set_inactive(const char *reason) {
    {
        std::lock_guard<std::mutex> lk(g_status_mu);
        g_status.active = 0;
        snprintf(g_status.reason, sizeof g_status.reason, "%s", reason ? reason : "");
        g_status.encodes++;
    }
}

// Each plugin links its own private copy of the encoder.
static std::string resourceRoot, buildDirectory;

void fsr4_live_set_resources(const char *root, const char *buildDir) {
    resourceRoot = root ? root : "";
    buildDirectory = buildDir ? buildDir : "";
}

const char *fsr4_live_resource_root() {
    return resourceRoot.empty() ? nullptr : resourceRoot.c_str();
}

const char *fsr4_live_build_dir() {
    return buildDirectory.empty() ? nullptr : buildDirectory.c_str();
}

static int profile = 5;
static int reducedGrid = 0;
static float sharpness = 0;
static int rcas = 0;

void fsr4_live_set_profile(int value) { profile = value; }
void fsr4_live_get_profile(int *out) { *out = profile; }
void fsr4_live_set_sharpness(float value, int enabled) {
    sharpness = value;
    rcas = enabled;
}
void fsr4_live_get_sharpness(float *value, int *enabled) {
    *value = sharpness;
    *enabled = rcas;
}
void fsr4_live_get_pixelization_strength(float *out) { *out = 0.5f; }
void fsr4_live_get_new_look(int *out) { *out = 1; }
void fsr4_live_set_lossy_grid(int enabled) { reducedGrid = enabled; }
void fsr4_live_get_lossy_grid(int *out) { *out = reducedGrid; }
void fsr4_live_get_lossy_grid_params(float *div, float *width, int *skip) {
    *div = *width = 0;
    *skip = 0;
}
void fsr4_live_get_lossy_grid_beta2(int *fastHistory, int *skipRules) {
#ifdef FSR4_UPSCALER_PLUGIN
    *fastHistory = 0;
#else
    const char *fast = std::getenv("FSR4_LOSSY_FAST_HISTORY");
    *fastHistory = fast && fast[0] == '1' && !fast[1];
#endif
    *skipRules = 0;
}

void fsr4_invalidate_live_owner(void *device, void *owner) {
#ifndef FSR4_LITE_ONLY
    fsr411_invalidate_owner(device, owner);
#endif
#ifndef FSR4_FULL_ONLY
    fsr412_invalidate_owner(device, owner);
#endif
}

void fsr4_release_live_owner(void *device, void *owner) {
#ifndef FSR4_LITE_ONLY
    fsr411_release_owner(device, owner);
#endif
#ifndef FSR4_FULL_ONLY
    fsr412_release_owner(device, owner);
#endif
}

static int fail_reason(const char *reason) {
    fsr4_live_set_inactive(reason);
    return 0;
}

static int fail_input_frame(const Fsr4LiveFrame *f, const char *reason) {
    fsr4_invalidate_live_owner(f->device, f->owner);
    return fail_reason(reason);
}

static bool surface_matches_texture(Fsr4InputSurface surface, id<MTLTexture> texture, id<MTLDevice> device) {
    return texture && texture.device == device && texture.width == surface.width && texture.height == surface.height;
}

int fsr4_encode_live_frame_v2(const Fsr4LiveFrameV2 *v2) {
    if (!fsr4_live_frame_v2_valid(v2)) return fail_reason("unsupported live frame ABI or truncated frame");
    const Fsr4LiveFrame *f = &v2->frame;
    if (!f->device || !f->commandBuffer || !f->color || !f->depth || !f->motion || !f->output)
        return fail_input_frame(f, "missing scaler textures or command buffer");
    id<MTLDevice> dev = (__bridge id<MTLDevice>)f->device;
    if (!surface_matches_texture(v2->geometry.color, (__bridge id<MTLTexture>)f->color, dev)
        || !surface_matches_texture(v2->geometry.depth, (__bridge id<MTLTexture>)f->depth, dev)
        || !surface_matches_texture(v2->geometry.motion, (__bridge id<MTLTexture>)f->motion, dev)
        || !surface_matches_texture(v2->geometry.output, (__bridge id<MTLTexture>)f->output, dev))
        return fail_input_frame(f, "input geometry/device disagrees with actual textures");
    if (f->exposure && [(__bridge id<MTLTexture>)f->exposure device] != dev)
        return fail_input_frame(f, "exposure texture belongs to a different device");

#ifndef FSR4_FULL_ONLY
    if (profile >= 5 && profile <= 8) {
#ifndef FSR4_LITE_ONLY
        fsr411_invalidate_owner(f->device, f->owner);
#endif
        return fsr412_encode_live_frame(v2);
    }
#endif
#ifndef FSR4_LITE_ONLY
    if ((profile >= 0 && profile <= 2) || profile == 4) {
#ifndef FSR4_FULL_ONLY
        fsr412_invalidate_owner(f->device, f->owner);
#endif
        return fsr411_encode_live_frame(v2);
    }
#endif
    return fail_input_frame(f, "unsupported FSR 4.1 profile");
}
