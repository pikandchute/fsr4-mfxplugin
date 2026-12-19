// SPDX-License-Identifier: MIT
#pragma once
#include "../fsr41x/fsr41x_reduced_grid.h"
#include <array>
#include <cstring>
#include <vector>

namespace fsr4_plugin {

// Both stock AMD arenas use the same layer layout. The first 1152 bytes
// belong to PRE. Each matrix and its following int32 bias start on 128 bytes.
// Native passes store all matrices first, then their biases, aligned to 64.
struct PackedModel {
    bool lite = false;
    std::vector<uint8_t> native;
    fsr41x_rg::RgHeadsTable heads{};
    std::array<uint8_t, 640> post{}, postMpp{};
    std::array<uint8_t, 1024> preProjection{};
    std::array<uint8_t, 512> liteWidePost{};
};

class Packer {
    const uint8_t *src;
    size_t cursor = 1152;
    std::vector<uint8_t> &dst;

    void align() { dst.resize((dst.size() + 63) & ~size_t(63)); }

    // Transform each 3x3 filter as (2G) g (2G)^T for exact SIMD Winograd.
    void winograd(size_t base) {
        constexpr int g[4][3] = {{2,0,0}, {1,1,1}, {1,-1,1}, {0,0,2}};
        align();
        for (auto &row : g) for (auto &col : g) {
            for (unsigned lane = 0; lane < 256; ++lane) {
                int sum = 0;
                for (int y = 0; y < 3; ++y) for (int x = 0; x < 3; ++x)
                    sum += row[y] * col[x] * int8_t(dst[base + (y*3+x)*256 + lane]);
                dst.push_back(uint8_t(sum));
                dst.push_back(uint8_t(uint16_t(sum) >> 8));
            }
        }
    }

    enum Block { Conv, Downsample, Transpose };
    void block(unsigned width, Block type = Conv) {
        struct Bias { size_t offset, bytes; };
        Bias biases[4];
        unsigned count = 0;
        auto matrix = [&](unsigned taps, unsigned inputs, unsigned outputs, bool transpose = false) {
            align();
            // 3x3 convolutions operate on independent 16-channel banks.
            // CT interleaves its four phases inside the input dimension.
            unsigned bank = taps == 9 ? 16 : outputs;
            for (unsigned group = 0; group < outputs; group += bank)
                for (unsigned index = 0; index < inputs*taps; ++index) {
                    unsigned tap = transpose ? index % taps : index / inputs;
                    unsigned in = transpose ? index / taps : index % inputs;
                    for (unsigned out = group; out < group + bank; ++out)
                        dst.push_back(src[cursor + (tap*outputs + out)*inputs + in]);
                }
            cursor += taps*inputs*outputs;
            biases[count++] = {cursor, outputs*4};
            cursor = (cursor + outputs*4 + 127) & ~size_t(127);
        };
        align();
        size_t base = dst.size();
        if (type == Downsample) {
            matrix(4, width, 2*width);
        } else {
            matrix(9, 16, width == 64 ? 32 : 16);
            matrix(1, width, 2*width);
            matrix(1, 2*width, width);
            if (type == Transpose) matrix(4, width, width/2, true);
        }
        for (unsigned i = 0; i < count; ++i) {
            align();
            auto bias = biases[i];
            dst.insert(dst.end(), src + bias.offset, src + bias.offset + bias.bytes);
        }
        if (type != Downsample && width != 64) winograd(base);
    }

    Packer(const uint8_t *bytes, std::vector<uint8_t> &out) : src(bytes), dst(out) {}

public:
    static bool pack(const void *bytes, size_t length, bool lite, PackedModel &out) {
        if (!bytes || length != (lite ? 27392u : 131072u)) return false;
        out.lite = lite;
        out.native.clear();
        out.native.reserve(lite ? 57920 : 193984);
        Packer p(static_cast<const uint8_t *>(bytes), out.native);
        // K32 projection interleaves the two banks of 16 halfs per channel.
        for (unsigned channel = 0; channel < 16; ++channel)
            for (unsigned bank = 0; bank < 2; ++bank)
                std::memcpy(out.preProjection.data() + channel*64 + bank*32,
                            p.src + bank*512 + channel*32, 32);
        p.block(16);
        if (!lite) p.block(16);
        p.block(16, Downsample);
        p.block(32);
        if (!lite) {
            p.block(32);
            p.block(32, Downsample);
            p.block(64);
            p.block(64);
            p.block(64, Transpose);
            p.block(32);
        }
        p.block(32, Transpose);
        if (!lite) p.block(16);
        p.block(16); // Fused POST convolution
        if (p.cursor + 640 != length) return false;

        // Each phase stores filter then recurrent. Metal expects the reverse.
        const auto *head = p.src + p.cursor;
        for (unsigned i = 0; i < 512; ++i) {
            auto value = head[i ^ 64];
            out.heads.weights[i] = int8_t(value);
            out.post[i] = value;
            // Lite wide POST transposes the raw projection without the phase swap.
            if (lite) out.liteWidePost[(i%16)*32 + i/16] = head[i];
            out.postMpp[128 + (i%16)*32 + i/16] = value;
        }
        for (unsigned i = 0; i < 32; ++i)
            std::memcpy(&out.heads.biases[i], head + 512 + ((i%8)^4)*4, 4);
        out.heads.scaleLog2E = 1.4426950408889634 / (lite ? 1024 : 2048);
        std::memcpy(out.post.data()+512, out.heads.biases, 128);
        std::memcpy(out.postMpp.data(), out.heads.biases, 128);
        return true;
    }
};
} // namespace fsr4_plugin

#ifdef __OBJC__
#import <Foundation/Foundation.h>
#include <CommonCrypto/CommonDigest.h>
namespace fsr4_plugin {
inline bool matches(const void *bytes, size_t size, const char *sha) {
    if (!bytes || !sha || strlen(sha) != 64 || size > UINT32_MAX) return false;
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(bytes, CC_LONG(size), digest);
    const char *hex = "0123456789abcdef";
    for (unsigned j = 0; j < sizeof(digest); ++j)
        if (sha[j*2] != hex[digest[j] >> 4] || sha[j*2+1] != hex[digest[j] & 15]) return false;
    return true;
}


const PackedModel &model(bool ultra);

// PassParams contains only geometry, offsets and quantization controls.
// Rebuild the padded constant records from the dispatch manifest.
inline NSData *parameters(NSDictionary *manifest) {
    NSDictionary *passes = manifest[@"passes"];
    if (passes.count != 4 && passes.count != 12) return nil;
    NSMutableData *data = [NSMutableData dataWithLength:(passes.count+1)*256];
    NSArray *entries = [passes.allValues arrayByAddingObject:manifest[@"auxiliary_passes"][@"post_cnb"] ?: @{}];
    for (NSDictionary *entry in entries) {
        NSUInteger offset = [entry[@"parameter_offset"] unsignedIntegerValue];
        if (offset % 256 || offset >= data.length) return nil;
        auto *words = (uint32_t *)((uint8_t *)data.mutableBytes + offset);
        auto append = [&](NSArray *values, unsigned count) {
            if (values.count != count) return false;
            for (NSNumber *value in values) *words++ = value.unsignedIntValue;
            return true;
        };
        if (!append(entry[@"input"],7) || !append(entry[@"output"],7)) return nil;
        if (!entry[@"skip"]) words += 7;
        else if (!append(entry[@"skip"],7)) return nil;
        if (!append(entry[@"weights"],4) || !append(entry[@"biases"],4) || [entry[@"q"] count] != 6) return nil;
        for (NSArray *q in entry[@"q"]) if (!append(q,4)) return nil;
    }
    return data;
}
} // namespace fsr4_plugin
#endif
