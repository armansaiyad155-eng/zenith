// Native launcher for Zenith.app: runs app.py inside this process (embedded Python), so macOS treats the
// process as Zenith (its name, Dock icon and camera/microphone permission prompts) rather than Python.app.
#include <Python.h>
#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    char exe[4096]; uint32_t n = sizeof exe;
    if (_NSGetExecutablePath(exe, &n) != 0) return 1;
    char real[4096]; realpath(exe, real);
    char *dir = dirname(real);  // .../Zenith.app/Contents/MacOS
    const char *home = getenv("HOME");
    // Code lives outside the bundle so updates never change the app's signature
    // (macOS ties Screen Recording / Accessibility approvals to it).
    char script[4096];
    snprintf(script, sizeof script, "%s/Library/Application Support/Zenith/src/app.py", home);
    (void)dir;
    char site[4096];
    snprintf(site, sizeof site, "%s/Library/Application Support/Zenith/venv/lib/python3.13/site-packages", home);
    setenv("ZENITH_SITE", site, 1);

    // Python libraries re-run sys.executable (this binary) as an interpreter for helper processes,
    // e.g. "Zenith -B -c <code>". Then act as plain Python (with Zenith's packages) and never start the app again.
    if (getenv("ZENITH_CHILD") || (argc > 1 && argv[1][0] == '-' && strncmp(argv[1], "-psn", 4) != 0)) {
        setenv("PYTHONPATH", site, 1);
        return Py_BytesMain(argc, argv);
    }
    setenv("ZENITH_CHILD", "1", 1);  // anything spawned from here on is a helper, not a second Zenith

    char *args[16]; int k = 0;
    args[k++] = "Zenith";
    args[k++] = script;
    for (int i = 1; i < argc && k < 15; i++) if (strncmp(argv[i], "-psn", 4) != 0) args[k++] = argv[i];
    args[k] = NULL;
    return Py_BytesMain(k, args);
}
