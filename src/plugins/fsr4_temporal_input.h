// SPDX-License-Identifier: MIT
// Convert the provider’s MetalFX scaler into the encoder input contract.
#pragma once
#import <MetalFX/MetalFX.h>
#import <objc/message.h>
#import "fsr4_live.h"

typedef struct {
    int flags[4];
    SEL offsets[8], depthReversedSel;
    uint64_t dimensions;
} Fsr4TemporalInput;

// Descriptor flags D3DMetal set before creating the scaler. Read on the
// descriptor itself (self of newTemporalScalerWithDevice:), then attached to
// the scaler object: jittered MVs, output-resolution MVs, auto exposure.
static int desc_flag(id desc, SEL sel) {
    if (![desc respondsToSelector:sel]) return -1;
    BOOL (*get)(id, SEL) = (BOOL (*)(id, SEL))objc_msgSend;
    return get(desc, sel) ? 1 : 0;
}

static void fsr4_prepare_scaler(id scaler, id desc, Fsr4TemporalInput *lifetime) {
    int jit = desc_flag(desc, @selector(isJitteredMotionVectorsEnabled));
    int outres = desc_flag(desc, @selector(isOutputResolutionMotionVectorsEnabled));
    int ae = desc_flag(desc, @selector(isAutoExposureEnabled));
    int props = desc_flag(desc, @selector(isInputContentPropertiesEnabled));
    lifetime->flags[0]=jit;lifetime->flags[1]=outres;lifetime->flags[2]=ae;lifetime->flags[3]=props;
    const char *names[]={"colorContentOffsetX","colorContentOffsetY","depthContentOffsetX","depthContentOffsetY",
                         "motionContentOffsetX","motionContentOffsetY","outputOffsetX","outputOffsetY"};
    for(unsigned i=0;i<8;++i){SEL sel=sel_registerName(names[i]);lifetime->offsets[i]=[scaler respondsToSelector:sel]?sel:NULL;}
    if ([scaler respondsToSelector:@selector(isDepthReversed)]) lifetime->depthReversedSel = @selector(isDepthReversed);
    else if ([scaler respondsToSelector:@selector(depthReversed)]) lifetime->depthReversedSel = @selector(depthReversed);
    else lifetime->depthReversedSel = NULL;
}

static NSUInteger optional_offset(id scaler,Fsr4TemporalInput *lifetime,unsigned index) {
    SEL sel=lifetime->offsets[index];if(!sel)return 0;
    NSUInteger (*get)(id, SEL) = (NSUInteger (*)(id, SEL))objc_msgSend;
    return get(scaler, sel);
}

static int capture_surface(Fsr4InputSurface *surface, id<MTLTexture> texture,
                           NSUInteger x, NSUInteger y) {
    if (texture.width > UINT32_MAX || texture.height > UINT32_MAX || x > UINT32_MAX || y > UINT32_MAX)
        return 0;
    surface->width = (uint32_t)texture.width;
    surface->height = (uint32_t)texture.height;
    surface->offsetX = (uint32_t)x; surface->offsetY = (uint32_t)y;
    return 1;
}

// Returns 1 if this encode was consumed by FSR4.
static int fsr4_encode_scaler(id scaler,id commandBuffer,Fsr4TemporalInput *lifetime,BOOL switched) {
    if(!lifetime)return 0;
    id<MTLFXTemporalScaler> s = scaler;
    id<MTLTexture> color = s.colorTexture;
    id<MTLTexture> depth = s.depthTexture;
    id<MTLTexture> motion = s.motionTexture;
    id<MTLTexture> output = s.outputTexture;
    if (!color || !depth || !motion || !output) { fsr4_live_set_inactive("scaler has no textures"); return 0; }
    NSUInteger rw = s.inputContentWidth, rh = s.inputContentHeight;
    // An unset content extent uses the descriptor's input size, never an
    // oversized backing texture. A half-specified extent is rejected by the
    // shared contract instead of independently guessing each dimension.
    if (!rw && !rh) { rw = s.inputWidth; rh = s.inputHeight; }
    const NSUInteger uw = s.outputWidth, uh = s.outputHeight;
    if (rw > UINT32_MAX || rh > UINT32_MAX || uw > UINT32_MAX || uh > UINT32_MAX
        || s.inputWidth > UINT32_MAX || s.inputHeight > UINT32_MAX) {
        fsr4_live_set_inactive("scaler size does not fit the input ABI"); return 0;
    }
    Fsr4LiveFrameV2 v2;
    memset(&v2, 0, sizeof v2);
    v2.structSize = sizeof v2;
    v2.abiVersion = FSR4_LIVE_FRAME_ABI_V2;
    Fsr4LiveFrame *f = &v2.frame;
    f->device = (__bridge void *)color.device;
    f->commandBuffer = (__bridge void *)commandBuffer;
    f->owner = (__bridge void *)scaler;
    f->color = (__bridge void *)color;
    f->depth = (__bridge void *)depth;
    f->motion = (__bridge void *)motion;
    f->output = (__bridge void *)output;
    f->exposure = (__bridge void *)s.exposureTexture;
    f->rw = (uint32_t)rw; f->rh = (uint32_t)rh;
    f->uw = (uint32_t)uw; f->uh = (uint32_t)uh;
    // Logical extents, including dynamic resolution, before alignment or padding.
    lifetime->dimensions = (rw | rh | uw | uh) <= UINT16_MAX
        ? rw | (rh << 16) | (uw << 32) | (uh << 48) : 0;
    // D3DMetal already performed the NGX -> MetalFX conversion. The public
    // MetalFX properties use the same pixel sampling / previous-current
    // conventions as FSR; no additional sign flip or exposure multiplication.
    f->jitterX = s.jitterOffsetX; f->jitterY = s.jitterOffsetY;
    f->mvScaleX = s.motionVectorScaleX; f->mvScaleY = s.motionVectorScaleY;
    f->preExposure = s.preExposure;
    f->reset = switched || s.reset;
    // macOS 27's private temporal scaler exposes `depthReversed` and its
    // setter but not the protocol's `isDepthReversed` getter, so the property
    // read traps with an unrecognized selector. Probe both spellings instead
    // of trusting the declared protocol conformance.
    const BOOL reversed = lifetime->depthReversedSel
        ? ((BOOL (*)(id, SEL))objc_msgSend)(s, lifetime->depthReversedSel)
        : NO;
    f->depthReversed = reversed ? 1 : 0;
    f->jitteredMV=lifetime->flags[0];f->outputResMV=lifetime->flags[1];
    f->autoExposure=lifetime->flags[2];v2.inputContentProperties=lifetime->flags[3];
    v2.geometry.maxInputWidth = (uint32_t)s.inputWidth;
    v2.geometry.maxInputHeight = (uint32_t)s.inputHeight;
    if (!capture_surface(&v2.geometry.color,color,optional_offset(scaler,lifetime,0),optional_offset(scaler,lifetime,1))
        || !capture_surface(&v2.geometry.depth,depth,optional_offset(scaler,lifetime,2),optional_offset(scaler,lifetime,3))
        || !capture_surface(&v2.geometry.motion,motion,optional_offset(scaler,lifetime,4),optional_offset(scaler,lifetime,5))
        || !capture_surface(&v2.geometry.output,output,optional_offset(scaler,lifetime,6),optional_offset(scaler,lifetime,7))) {
        fsr4_live_set_inactive("texture size or offset does not fit the input ABI"); return 0;
    }
    f->mvOffX = v2.geometry.motion.offsetX; f->mvOffY = v2.geometry.motion.offsetY;
    return fsr4_encode_live_frame_v2(&v2);
}
