// empire_probe.cpp (v6) - logging probe for the Spore galaxy-map overlay bug.
//
// Built as a 32-bit dinput8.dll and dropped into SporeBin\. SporeApp.exe imports only
// DirectInput8Create from dinput8.dll, so we forward that call to the real system DLL
// and otherwise just watch the game. No debugger involved. Nothing in the game's
// behaviour is changed: every hook only counts and passes the call on.
//
// v1 hooks (addresses for the 2024-10-01 exe, imagebase 0x400000, rebased at runtime):
//   * vtable slot @0x14948B0 -> 0xFEB770 : galaxy render-layer callback (empire lines).
//   * call @0xFEB9A4 -> 0xFEB510         : "draw one empire's lines".
// v2 adds Direct3D 9 counters (via the exe's import of d3d9!Direct3DCreate9):
//   frames (Present), DrawIndexedPrimitive / DrawPrimitive / *UP calls, total primitives,
//   largest NumVertices seen in one DrawIndexedPrimitive, failed draw calls.
// Once per second it appends one line to empire_probe.log next to this DLL.

#include <windows.h>
#include <d3d9.h>
#include <stdio.h>
#include <stdint.h>
#include <intrin.h>

#pragma comment(linker, "/EXPORT:DirectInput8Create=_DirectInput8Create@20")

// ------------------------------------------------------------------ dinput8 forwarding
typedef HRESULT(WINAPI* DI8Create_t)(HINSTANCE, DWORD, REFIID, LPVOID*, LPUNKNOWN);
static DI8Create_t g_realCreate = nullptr;

extern "C" HRESULT WINAPI DirectInput8Create(HINSTANCE h, DWORD ver, REFIID riid, LPVOID* out, LPUNKNOWN outer)
{
    if (!g_realCreate) {
        char path[MAX_PATH];
        GetSystemDirectoryA(path, MAX_PATH);          // SysWOW64 for a 32-bit process
        strcat_s(path, "\\dinput8.dll");
        HMODULE m = LoadLibraryA(path);
        if (m) g_realCreate = (DI8Create_t)GetProcAddress(m, "DirectInput8Create");
    }
    return g_realCreate ? g_realCreate(h, ver, riid, out, outer) : E_FAIL;
}

// ------------------------------------------------------------------ logging
static char g_logPath[MAX_PATH];

static void Log(const char* fmt, ...)
{
    FILE* f = nullptr;
    if (fopen_s(&f, g_logPath, "a") != 0 || !f) return;
    SYSTEMTIME t; GetLocalTime(&t);
    fprintf(f, "%02d:%02d:%02d ", t.wHour, t.wMinute, t.wSecond);
    va_list ap; va_start(ap, fmt); vfprintf(f, fmt, ap); va_end(ap);
    fputc('\n', f);
    fclose(f);
}

static bool WriteMem(void* where, const void* bytes, size_t n)
{
    DWORD old;
    if (!VirtualProtect(where, n, PAGE_EXECUTE_READWRITE, &old)) return false;
    memcpy(where, bytes, n);
    VirtualProtect(where, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), where, n);
    return true;
}

// ------------------------------------------------------------------ game addresses
static const uintptr_t IMAGEBASE      = 0x400000;
static const uintptr_t VT_LAYER_SLOT  = 0x14948B0;  // .rdata, holds 0xFEB770
static const uintptr_t FN_LAYER       = 0xFEB770;
static const uintptr_t CALL_DRAW      = 0xFEB9A4;   // E8 rel32 -> 0xFEB510
static const uintptr_t FN_DRAW        = 0xFEB510;
static const uintptr_t VEC_QUERY      = 0x16DABFC;  // {begin, end, cap}
static const uintptr_t VEC_UNIQUE     = 0x16DABE4;
static const uintptr_t OBJ_RADIUS     = 0x16DBA14;  // object whose +0x4C is the query radius

static uintptr_t g_delta = 0;
static inline uintptr_t A(uintptr_t va) { return va + g_delta; }

// ------------------------------------------------------------------ counters
extern "C" {
    volatile LONG g_layerCalls = 0;
    volatile LONG g_layer17 = 0;
    volatile LONG g_draws = 0;
    uintptr_t g_origLayer = 0;
    uintptr_t g_origDraw = 0;
}
static volatile LONG g_frames = 0, g_dip = 0, g_dp = 0, g_dpup = 0, g_dipup = 0, g_fail = 0;
static volatile LONG g_prims = 0, g_maxVerts = 0, g_bigDip = 0;

// ------------------------------------------------------------------ game hooks (v1)
__declspec(naked) static void LayerHook()
{
    __asm {
        inc dword ptr [g_layerCalls]
        cmp dword ptr [esp + 8], 0x17
        jne skip
        inc dword ptr [g_layer17]
    skip:
        jmp dword ptr [g_origLayer]
    }
}

__declspec(naked) static void DrawHook()
{
    __asm {
        inc dword ptr [g_draws]
        jmp dword ptr [g_origDraw]
    }
}

static long VecCount(uintptr_t vec)
{
    uintptr_t b = *(volatile uintptr_t*)A(vec);
    uintptr_t e = *(volatile uintptr_t*)A(vec + 4);
    return (e >= b) ? (long)((e - b) / 4) : -1;
}

// ---- v5: engine render queue drawer 0x6EA470 (thiscall, arg1 = queue index) and its cull test 0x700120.
// Queue i: begin = [r + (i*5+0x41)*4], end = [r + i*20 + 0x108], 8-byte entries {key, drawable*}.
static const uintptr_t FN_QUEUE = 0x6EA470, CALL_QUEUE1 = 0x6F01F6, CALL_QUEUE2 = 0x6F0303;
static const uintptr_t FN_CULL = 0x700120, CALL_CULL = 0x6EA5A7;
extern "C" {
    uintptr_t g_origQueue = 0, g_origCull = 0;
    volatile LONG g_cullCalls = 0, g_culled = 0;
}
static volatile LONG g_qCalls[16], g_qSum[16], g_qMax[16];
static volatile uintptr_t g_lastR = 0;   // v6: renderer object seen by the queue drawer

extern "C" void __cdecl RecordQueue(uintptr_t r, int idx)
{
    if (idx < 0 || idx > 15 || !r) return;
    g_lastR = r;
    uintptr_t b = *(uintptr_t*)(r + (idx * 5 + 0x41) * 4);
    uintptr_t e = *(uintptr_t*)(r + idx * 20 + 0x108);
    LONG n = (e >= b) ? (LONG)((e - b) / 8) : -1;
    g_qCalls[idx]++; g_qSum[idx] += n;
    if (n > g_qMax[idx]) g_qMax[idx] = n;
}

__declspec(naked) static void QueueHook()
{
    __asm {
        pushad
        push dword ptr [esp + 36]
        push ecx
        call RecordQueue
        add esp, 8
        popad
        jmp dword ptr [g_origQueue]
    }
}

__declspec(naked) static void CullHook()
{
    __asm {
        push dword ptr [esp + 12]
        push dword ptr [esp + 12]
        push dword ptr [esp + 12]
        call dword ptr [g_origCull]
        inc dword ptr [g_cullCalls]
        test al, 0x40
        jz notculled
        inc dword ptr [g_culled]
    notculled:
        ret 12
    }
}

static bool RedirectCall(uintptr_t site, uintptr_t expectTarget, void* hook)
{
    uint8_t* call = (uint8_t*)A(site);
    if (call[0] != 0xE8) return false;
    if ((uintptr_t)(call + 5 + *(int32_t*)(call + 1)) != A(expectTarget)) return false;
    int32_t rel = (int32_t)((uintptr_t)hook - (uintptr_t)(call + 5));
    return WriteMem(call + 1, &rel, 4);
}

static bool TryInstallGameHooks()
{
    // .text is decrypted by Steam's DRM stub after DLLs load, so wait for real code.
    uint8_t* call = (uint8_t*)A(CALL_DRAW);
    if (call[0] != 0xE8) return false;
    int32_t rel = *(int32_t*)(call + 1);
    if ((uintptr_t)(call + 5 + rel) != A(FN_DRAW)) return false;
    uintptr_t* slot = (uintptr_t*)A(VT_LAYER_SLOT);
    if (*slot != A(FN_LAYER)) return false;

    g_origDraw = A(FN_DRAW);
    int32_t newRel = (int32_t)((uintptr_t)&DrawHook - (uintptr_t)(call + 5));
    if (!WriteMem(call + 1, &newRel, 4)) return false;

    g_origLayer = *slot;
    uintptr_t hook = (uintptr_t)&LayerHook;
    if (!WriteMem(slot, &hook, 4)) return false;
    g_origQueue = A(FN_QUEUE); g_origCull = A(FN_CULL);
    bool q1 = RedirectCall(CALL_QUEUE1, FN_QUEUE, (void*)&QueueHook);
    bool q2 = RedirectCall(CALL_QUEUE2, FN_QUEUE, (void*)&QueueHook);
    bool cu = RedirectCall(CALL_CULL, FN_CULL, (void*)&CullHook);
    Log("v5 hooks: queue1 %d queue2 %d cull %d", q1, q2, cu);
    return true;
}

// ------------------------------------------------------------------ Direct3D 9 hooks (v2)
typedef IDirect3D9* (WINAPI* Create9_t)(UINT);
typedef HRESULT(STDMETHODCALLTYPE* CreateDevice_t)(IDirect3D9*, UINT, D3DDEVTYPE, HWND, DWORD, D3DPRESENT_PARAMETERS*, IDirect3DDevice9**);
typedef HRESULT(STDMETHODCALLTYPE* Present_t)(IDirect3DDevice9*, const RECT*, const RECT*, HWND, const RGNDATA*);
typedef HRESULT(STDMETHODCALLTYPE* DP_t)(IDirect3DDevice9*, D3DPRIMITIVETYPE, UINT, UINT);
typedef HRESULT(STDMETHODCALLTYPE* DIP_t)(IDirect3DDevice9*, D3DPRIMITIVETYPE, INT, UINT, UINT, UINT, UINT);
typedef HRESULT(STDMETHODCALLTYPE* DPUP_t)(IDirect3DDevice9*, D3DPRIMITIVETYPE, UINT, const void*, UINT);
typedef HRESULT(STDMETHODCALLTYPE* DIPUP_t)(IDirect3DDevice9*, D3DPRIMITIVETYPE, UINT, UINT, UINT, const void*, D3DFORMAT, const void*, UINT);

static Create9_t g_origCreate9;
static CreateDevice_t g_origCreateDevice;
static Present_t g_origPresent;
static DP_t g_origDP;
static DIP_t g_origDIP;
static DPUP_t g_origDPUP;
static DIPUP_t g_origDIPUP;
static bool g_deviceHooked = false;

static HRESULT STDMETHODCALLTYPE HPresent(IDirect3DDevice9* d, const RECT* a, const RECT* b, HWND w, const RGNDATA* r)
{
    InterlockedIncrement(&g_frames);
    return g_origPresent(d, a, b, w, r);
}
static HRESULT STDMETHODCALLTYPE HDP(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, UINT sv, UINT pc)
{
    InterlockedIncrement(&g_dp); InterlockedExchangeAdd(&g_prims, (LONG)pc);
    HRESULT hr = g_origDP(d, t, sv, pc);
    if (FAILED(hr)) InterlockedIncrement(&g_fail);
    return hr;
}
// ---- v4: who calls DrawIndexedPrimitive? Histogram of the first few exe return addresses on the stack.
static uintptr_t g_textLo = 0, g_textHi = 0;
static const int SIG_DEPTH = 4, SIG_SLOTS = 4096;
struct SigEntry { uintptr_t ra[SIG_DEPTH]; LONG count; };
static SigEntry g_sig[SIG_SLOTS];
static CRITICAL_SECTION g_sigLock;
static volatile LONG g_sigOverflow = 0;

static bool LooksLikeReturn(uintptr_t a)
{
    if (a < g_textLo + 8 || a >= g_textHi) return false;
    const uint8_t* p = (const uint8_t*)a;
    return p[-5] == 0xE8 || (p[-6] == 0xFF && (p[-5] & 0x38) == 0x10) || (p[-2] == 0xFF && (p[-1] & 0x38) == 0x10)
        || (p[-3] == 0xFF && (p[-2] & 0x38) == 0x10);
}

static void RecordCaller(uintptr_t* stack)
{
    if (!g_textLo) return;
    SigEntry e = {};
    int n = 0;
    __try {
        for (int i = 0; i < 160 && n < SIG_DEPTH; ++i)
            if (LooksLikeReturn(stack[i])) e.ra[n++] = stack[i];
    } __except (EXCEPTION_EXECUTE_HANDLER) {}
    uint32_t h = 2166136261u;
    for (int i = 0; i < SIG_DEPTH; ++i) h = (h ^ (uint32_t)e.ra[i]) * 16777619u;
    EnterCriticalSection(&g_sigLock);
    for (int probe = 0; probe < 32; ++probe) {
        SigEntry& s = g_sig[(h + probe) & (SIG_SLOTS - 1)];
        if (s.count == 0) { s = e; s.count = 1; LeaveCriticalSection(&g_sigLock); return; }
        if (!memcmp(s.ra, e.ra, sizeof(e.ra))) { ++s.count; LeaveCriticalSection(&g_sigLock); return; }
    }
    LeaveCriticalSection(&g_sigLock);
    InterlockedIncrement(&g_sigOverflow);
}

static void DumpCallers(int seconds)
{
    static SigEntry snap[SIG_SLOTS];
    EnterCriticalSection(&g_sigLock);
    memcpy(snap, g_sig, sizeof(snap));
    memset(g_sig, 0, sizeof(g_sig));
    LeaveCriticalSection(&g_sigLock);
    LONG total = 0;
    for (int i = 0; i < SIG_SLOTS; ++i) total += snap[i].count;
    if (!total) return;
    Log("--- DIP callers, last %d s: %ld draws, overflow %ld. count  return-addresses (exe VA, innermost first)", seconds, total, InterlockedExchange(&g_sigOverflow, 0));
    for (int k = 0; k < 15; ++k) {
        int best = -1;
        for (int i = 0; i < SIG_SLOTS; ++i) if (snap[i].count && (best < 0 || snap[i].count > snap[best].count)) best = i;
        if (best < 0) break;
        SigEntry& s = snap[best];
        Log("   %8ld  %08X %08X %08X %08X", s.count,
            (unsigned)(s.ra[0] ? s.ra[0] - g_delta : 0), (unsigned)(s.ra[1] ? s.ra[1] - g_delta : 0),
            (unsigned)(s.ra[2] ? s.ra[2] - g_delta : 0), (unsigned)(s.ra[3] ? s.ra[3] - g_delta : 0));
        s.count = 0;
    }
}

static HRESULT STDMETHODCALLTYPE HDIP(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, INT bv, UINT mi, UINT nv, UINT si, UINT pc)
{
    RecordCaller((uintptr_t*)_AddressOfReturnAddress());
    InterlockedIncrement(&g_dip); InterlockedExchangeAdd(&g_prims, (LONG)pc);
    if ((LONG)nv > g_maxVerts) g_maxVerts = (LONG)nv;
    if (nv > 65535) InterlockedIncrement(&g_bigDip);
    HRESULT hr = g_origDIP(d, t, bv, mi, nv, si, pc);
    if (FAILED(hr)) InterlockedIncrement(&g_fail);
    return hr;
}
static HRESULT STDMETHODCALLTYPE HDPUP(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, UINT pc, const void* p, UINT s)
{
    InterlockedIncrement(&g_dpup); InterlockedExchangeAdd(&g_prims, (LONG)pc);
    HRESULT hr = g_origDPUP(d, t, pc, p, s);
    if (FAILED(hr)) InterlockedIncrement(&g_fail);
    return hr;
}
static HRESULT STDMETHODCALLTYPE HDIPUP(IDirect3DDevice9* d, D3DPRIMITIVETYPE t, UINT mi, UINT nv, UINT pc, const void* i, D3DFORMAT f, const void* v, UINT s)
{
    InterlockedIncrement(&g_dipup); InterlockedExchangeAdd(&g_prims, (LONG)pc);
    HRESULT hr = g_origDIPUP(d, t, mi, nv, pc, i, f, v, s);
    if (FAILED(hr)) InterlockedIncrement(&g_fail);
    return hr;
}

template <class T> static void HookSlot(void** vtbl, int idx, T hook, T* orig)
{
    *orig = (T)vtbl[idx];
    void* h = (void*)hook;
    WriteMem(&vtbl[idx], &h, sizeof(h));
}

static HRESULT STDMETHODCALLTYPE HCreateDevice(IDirect3D9* self, UINT ad, D3DDEVTYPE ty, HWND w, DWORD fl,
                                               D3DPRESENT_PARAMETERS* pp, IDirect3DDevice9** out)
{
    HRESULT hr = g_origCreateDevice(self, ad, ty, w, fl, pp, out);
    if (SUCCEEDED(hr) && out && *out && !g_deviceHooked) {
        void** vt = *(void***)*out;
        HookSlot(vt, 17, (Present_t)HPresent, &g_origPresent);
        HookSlot(vt, 81, (DP_t)HDP, &g_origDP);
        HookSlot(vt, 82, (DIP_t)HDIP, &g_origDIP);
        HookSlot(vt, 83, (DPUP_t)HDPUP, &g_origDPUP);
        HookSlot(vt, 84, (DIPUP_t)HDIPUP, &g_origDIPUP);
        g_deviceHooked = true;
        Log("D3D device created and hooked (%ux%u)", pp ? pp->BackBufferWidth : 0, pp ? pp->BackBufferHeight : 0);
    }
    return hr;
}

static IDirect3D9* WINAPI HCreate9(UINT sdk)
{
    IDirect3D9* d = g_origCreate9(sdk);
    if (d && !g_origCreateDevice) {
        void** vt = *(void***)d;
        HookSlot(vt, 16, (CreateDevice_t)HCreateDevice, &g_origCreateDevice);
        Log("Direct3DCreate9 intercepted");
    }
    return d;
}

// Replace every copy of d3d9!Direct3DCreate9's address inside the exe image (its IAT slot).
static int PatchCreate9Import()
{
    HMODULE d3d = GetModuleHandleA("d3d9.dll");
    if (!d3d) return 0;
    uintptr_t real = (uintptr_t)GetProcAddress(d3d, "Direct3DCreate9");
    if (!real) return 0;
    g_origCreate9 = (Create9_t)real;
    uint8_t* base = (uint8_t*)GetModuleHandleA(nullptr);
    IMAGE_NT_HEADERS* nt = (IMAGE_NT_HEADERS*)(base + ((IMAGE_DOS_HEADER*)base)->e_lfanew);
    IMAGE_SECTION_HEADER* s = IMAGE_FIRST_SECTION(nt);
    int n = 0;
    uintptr_t hook = (uintptr_t)&HCreate9;
    for (int i = 0; i < nt->FileHeader.NumberOfSections; ++i, ++s) {
        if (memcmp(s->Name, ".rdata", 6) && memcmp(s->Name, ".data", 5)) continue;
        uintptr_t* p = (uintptr_t*)(base + s->VirtualAddress);
        size_t cnt = s->Misc.VirtualSize / 4;
        for (size_t k = 0; k < cnt; ++k)
            if (p[k] == real && WriteMem(&p[k], &hook, 4)) ++n;
    }
    return n;
}

// ------------------------------------------------------------------ main thread
static DWORD WINAPI ProbeThread(LPVOID)
{
    g_delta = (uintptr_t)GetModuleHandleA(nullptr) - IMAGEBASE;
    g_textLo = A(0x401000); g_textHi = A(0x401000 + 0xFCAF2A);
    Log("empire_probe v6 loaded, exe base %08X (delta %08X)", (unsigned)(IMAGEBASE + g_delta), (unsigned)g_delta);

    // Patch the d3d9 import as early as possible (before the game creates its device).
    int patched = 0;
    for (int i = 0; i < 20000 && !patched; ++i) { patched = PatchCreate9Import(); if (!patched) Sleep(1); }
    Log(patched ? "d3d9 import patched (%d slot)" : "d3d9 import NOT found - no D3D counts this run", patched);

    bool ok = false;
    for (int i = 0; i < 12000 && !ok; ++i) { ok = TryInstallGameHooks(); if (!ok) Sleep(10); }   // up to 2 minutes
    Log(ok ? "game hooks installed" : "game hooks NOT installed (code never matched) - wrong exe version?");
    Log("columns (per second): fps | lines: layer17 empireDraws query unique | d3d: DIP DP DPUP DIPUP prims maxVerts big>65535 failed");

    LONG last[11] = {};
    for (;;) {
        Sleep(1000);
        LONG cur[11] = { g_frames, g_layer17, g_draws, g_dip, g_dp, g_dpup, g_dipup, g_prims, g_bigDip, g_fail, g_layerCalls };
        LONG mv = InterlockedExchange(&g_maxVerts, 0);
        // v3: the lines-pass star query radius = [[0x16DBA14]+0x4C] (0x16DBA14 holds an object ptr).
        float rad[8] = {};
        uintptr_t obj = *(volatile uintptr_t*)A(OBJ_RADIUS);
        if (obj) memcpy(rad, (void*)(obj + 0x40), sizeof(rad));
        Log("fps %ld | lines %ld %ld q%ld u%ld R %.1f [+40..+5C %.1f %.1f %.1f %.1f %.1f %.1f %.1f %.1f] | d3d %ld %ld %ld %ld prims %ld maxV %ld big %ld fail %ld",
            cur[0] - last[0], cur[1] - last[1], cur[2] - last[2], VecCount(VEC_QUERY), VecCount(VEC_UNIQUE),
            rad[3], rad[0], rad[1], rad[2], rad[3], rad[4], rad[5], rad[6], rad[7],
            cur[3] - last[3], cur[4] - last[4], cur[5] - last[5], cur[6] - last[6], cur[7] - last[7],
            mv, cur[8] - last[8], cur[9] - last[9]);
        memcpy(last, cur, sizeof(last));
        {
            char buf[1024]; int o = 0;
            for (int i = 0; i < 16; ++i) {
                LONG k = InterlockedExchange(&g_qCalls[i], 0), s = InterlockedExchange(&g_qSum[i], 0), m = InterlockedExchange(&g_qMax[i], 0);
                if (k) o += sprintf_s(buf + o, sizeof(buf) - o, " q%d:%ldx avg%ld max%ld", i, k, s / k, m);
            }
            LONG cc = InterlockedExchange(&g_cullCalls, 0), cd = InterlockedExchange(&g_culled, 0);
            Log("   queues%s | cull tests %ld culled %ld", o ? buf : " (none)", cc, cd);
        }
        {
            // v6: drawable pools. Pool A: 0x70-byte entries [r+0x48,r+0x4C), visible list of uint16 indices [r+0x5C,r+0x60).
            // Pool B: 0x70-byte entries [r+0x174,r+0x178). Index >= 65536 cannot be stored in the uint16 visible list.
            uintptr_t r = g_lastR;
            if (r) {
                uintptr_t a0 = *(uintptr_t*)(r + 0x48), a1 = *(uintptr_t*)(r + 0x4C), a2 = *(uintptr_t*)(r + 0x50);
                uintptr_t v0 = *(uintptr_t*)(r + 0x5C), v1 = *(uintptr_t*)(r + 0x60);
                uintptr_t b0 = *(uintptr_t*)(r + 0x174), b1 = *(uintptr_t*)(r + 0x178);
                Log("   poolA %ld (cap %ld) visibleList %ld | poolB %ld   %s",
                    (long)((a1 - a0) / 0x70), (long)((a2 - a0) / 0x70), (long)((v1 - v0) / 2), (long)((b1 - b0) / 0x70),
                    (a1 - a0) / 0x70 > 65536 ? "<<< poolA OVER 65536" : "");
            }
        }
        static int tick = 0;
        if (++tick % 5 == 0) DumpCallers(5);
    }
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(inst);
        InitializeCriticalSection(&g_sigLock);
        GetModuleFileNameA(inst, g_logPath, MAX_PATH);
        char* slash = strrchr(g_logPath, '\\');
        strcpy_s(slash ? slash + 1 : g_logPath, MAX_PATH - (slash ? (slash + 1 - g_logPath) : 0), "empire_probe.log");
        CreateThread(nullptr, 0, ProbeThread, nullptr, 0, nullptr);
    }
    return TRUE;
}
