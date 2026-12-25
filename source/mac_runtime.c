// Restricted CPython host. Only fixed, signed application resources may run.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int resolve(char *path, const char *root, const char *suffix) {
    char actual[PATH_MAX];
    int n = snprintf(path, PATH_MAX, "%s/%s", root, suffix);
    return n > 0 && n < PATH_MAX && realpath(path, actual) != NULL &&
           strcmp(path, actual) == 0 && access(path, R_OK) == 0;
}

static PyStatus add_path(PyConfig *config, const char *path) {
    wchar_t *decoded = Py_DecodeLocale(path, NULL);
    if (!decoded) return PyStatus_Error("Invalid application path");
    PyStatus status = PyWideStringList_Append(&config->module_search_paths, decoded);
    PyMem_RawFree(decoded);
    return status;
}

int main(int argc, char **argv) {
    const char *entry;
    if (argc == 8 && strcmp(argv[1], "transport") == 0)
        entry = "Resources/mac_transport.py";
    else if (argc == 8 && strcmp(argv[1], "media") == 0)
        entry = "Resources/mac_media.py";
    else if (argc == 2 && strcmp(argv[1], "check") == 0)
        entry = "Resources/mac_runtime_check.py";
#ifdef DEDGE_BUNDLE_CHECK
    else if (argc == 7 && strcmp(argv[1], "loopback") == 0)
        entry = "Resources/embedded_session.py";
#endif
    else return 64;

    char raw[PATH_MAX], exe[PATH_MAX], root[PATH_MAX];
    char archive[PATH_MAX], frameworks[PATH_MAX], script[PATH_MAX];
    uint32_t size = sizeof(raw);
    if (_NSGetExecutablePath(raw, &size) != 0 || !realpath(raw, exe)) return 66;
    const char suffix[] = "/Helpers/dedge-runtime";
    size_t length = strlen(exe);
    if (length <= sizeof(suffix) - 1) return 66;
    length -= sizeof(suffix) - 1;
    if (strcmp(exe + length, suffix) != 0) return 66;
    memcpy(root, exe, length);
    root[length] = '\0';
    if (!resolve(archive, root, "Resources/python314.zip") ||
        !resolve(frameworks, root, "Frameworks") ||
        !resolve(script, root, entry)) return 66;

    // Do not inherit a developer's Python, OpenSSL configuration or key log.
    unsetenv("__PYVENV_LAUNCHER__");
    unsetenv("PYTHONEXECUTABLE");
    unsetenv("SSLKEYLOGFILE");
    unsetenv("OPENSSL_MODULES");
    if (setenv("OPENSSL_CONF", "/dev/null", 1) != 0) return 70;

    PyPreConfig pre;
    PyPreConfig_InitIsolatedConfig(&pre);
    pre.utf8_mode = 1;
    PyStatus status = Py_PreInitialize(&pre);
    if (PyStatus_Exception(status)) return 70;
    PyConfig cfg;
    PyConfig_InitIsolatedConfig(&cfg);
    cfg.use_environment = 0;
    cfg.parse_argv = 0;
    cfg.safe_path = 1;
    cfg.site_import = 0;
    cfg.user_site_directory = 0;
    cfg.write_bytecode = 0;
    cfg.buffered_stdio = 0;
    cfg.install_signal_handlers = 1;
    cfg.remote_debug = 0;
    cfg.module_search_paths_set = 1;
#define TRY(call) do { status = (call); if (PyStatus_Exception(status)) goto fail; } while (0)
    argv[1] = script;
    TRY(PyConfig_SetBytesArgv(&cfg, argc - 1, argv + 1));
    TRY(PyConfig_SetBytesString(&cfg, &cfg.program_name, exe));
    TRY(PyConfig_SetBytesString(&cfg, &cfg.executable, exe));
    TRY(PyConfig_SetBytesString(&cfg, &cfg.home, root));
    TRY(PyConfig_SetBytesString(&cfg, &cfg.run_filename, script));
    TRY(add_path(&cfg, archive));
    TRY(add_path(&cfg, frameworks));
    TRY(Py_InitializeFromConfig(&cfg));
    PyConfig_Clear(&cfg);
    return Py_RunMain();
fail:
    PyConfig_Clear(&cfg);
    fputs("dedge could not initialize its bundled runtime.\n", stderr);
    return 70;
}
