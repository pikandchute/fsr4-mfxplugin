// SPDX-License-Identifier: MIT
// Shared resource identities for the well-known models in docs/mfxswitch_weights.json.
#pragma once
#include <stddef.h>

typedef struct {
    const char *modelID;
    size_t bytes;
    const char *common;
    const char *ultraPerformance;
} MFXSwitchFSRInitializers;

static const MFXSwitchFSRInitializers MFXSwitchFSR411 = {
    "mfx.amd.fsr.4.1.1", 131072,
    "a54e552ff69a3f7199861417f7ae461d1f67f636ab532c6ec9d8ea5d2963735a",
    "3c42fc6eabfa9b5b1e489df0e9b2f58e3f9fa22048c584f6839bb27d32a0640e"
};

static const MFXSwitchFSRInitializers MFXSwitchFSR412 = {
    "mfx.amd.fsr.4.1.2", 27392,
    "4b9898da719dc2dca5dc45fd71dec5f80bdb9886a580fe3038af59efe637d55e",
    "4c57292d9963e82dec86134060eef0c2b66214cd1a31a9e9bc73739b5fe2d1d7"
};
