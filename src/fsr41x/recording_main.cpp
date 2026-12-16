#include <string>
#include <vector>
#include <cstdio>
#include <cstdlib>
#include <cstring>

int fsr411_main(int argc, char **argv);
int fsr412_main(int argc, char **argv);

int main(int argc, char** argv) {
    const char *versionEnv = getenv("FSR4_VERSION");
    std::string version = versionEnv && *versionEnv ? versionEnv : "4.1.2";
    std::vector<char *> versionArgs = {argv[0]};
    bool versionSeen = false;
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--fsr-version")) {
            if (versionSeen || ++i >= argc) {
                fprintf(stderr, "--fsr-version requires one version: 4.1.1 or 4.1.2\n"); return 2;
            }
            version = argv[i]; versionSeen = true;
        } else versionArgs.push_back(argv[i]);
    }
    argc = (int)versionArgs.size(); versionArgs.push_back(nullptr); argv = versionArgs.data();
    if (version != "4.1.1" && version != "4.1.2") {
        fprintf(stderr, "--fsr-version / FSR4_VERSION must be 4.1.1 or 4.1.2\n"); return 2;
    }
    return version == "4.1.2" ? fsr412_main(argc, argv) : fsr411_main(argc, argv);
}
