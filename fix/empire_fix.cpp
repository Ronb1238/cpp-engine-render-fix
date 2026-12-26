// empire_fix.cpp - fixes the Spore galaxy-map "icons vanish past ~880 planets" bug.
//
// Built as a 32-bit dinput8.dll for SporeBin\ (SporeApp.exe imports only DirectInput8Create
// from dinput8.dll; we forward it to the real system DLL). Nothing is written to the exe on disk.
//
// THE BUG (SporeApp.exe 2024-10-01): the engine renderer keeps a pool of 0x70-byte drawables
// [r+0x48, r+0x4C) and a "visible list" of their indices at [r+0x5C, r+0x60) stored as uint16.
// SetVisible (0x6ED1A0) pushes `movzx eax, bx` -> any drawable index >= 65536 is stored as
// index-65536, so it is never drawn and (because its "in list" flag +0x49 is set) never re-added.
// A big empire pushes the pool past 65,536 (853 planets: 57,621 = fine, 941 planets: 82,222 = broken).
//
// THE FIX: indices >= 65536 go into a 32-bit side list kept here (one per renderer object);
// indices below that still use the game's own list and code, unchanged. Three patches:
//   1. call @0x6ED1FD (SetVisible's push_back): idx >= 65536 -> our side list.
//   2. jmp  @0x6F01B9 (end of the queue builder's loop over the visible list): run the same
//      per-drawable logic for the side list (drop hidden ones, compute sort key, push render-queue
//      entry, layer flags), then continue with the game's code.
//   3. jmp  @0x6E867A (end of the per-visible-drawable update loop that fills drawable+0x68 when
//      r+0x1E0 is set): do the same for the side list.
// Debug-only bbox loops at 0x6EA0F2/0x6EA134 are not patched (they just won't show side items).
// The second pool at r+0x174 (visible list r+0x188) has the same 16-bit limit but is empty in
// practice and is not patched.
//
// Log: empire_fix.log next to the DLL (startup checks + a status line every 10 s).

#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <vector>

// 1 = also hook and count the galaxy empire-lines pass (used to rule out the fix as the cause of
// missing empire lines; the galaxy map's "my empire" filter was simply off). 0 = fix only.
#define LINE_DIAGNOSTICS 0

#pragma comment(linker, "/EXPORT:DirectInput8Create=_DirectInput8Create@20")

// ------------------------------------------------------------------ dinput8 forwarding
typedef HRESULT(WINAPI* DI8Create_t)(HINSTANCE, DWORD, REFIID, LPVOID*, LPUNKNOWN);
static DI8Create_t g_realCreate = nullptr;

extern "C" HRESULT WINAPI DirectInput8Create(HINSTANCE h, DWORD ver, REFIID riid, LPVOID* out, LPUNKNOWN outer)
{
    if (!g_realCreate) {
        char path[MAX_PATH];
        GetSystemDirectoryA(path, MAX_PATH);
        strcat_s(path, "\\dinput8.dll");
        HMODULE m = LoadLibraryA(path);
        if (m) g_realCreate = (DI8Create_t)GetProcAddress(m, "DirectInput8Create");
    }
    return g_realCreate ? g_realCreate(h, ver, riid, out, outer) : E_FAIL;
}

// ------------------------------------------------------------------ logging / memory helpers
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

// ------------------------------------------------------------------ addresses (imagebase 0x400000)
static const uintptr_t IMAGEBASE       = 0x400000;
static const uintptr_t SITE_PUSH       = 0x6ED1FD;  // call 0x6F66A0 (push_back uint16) inside SetVisible
static const uintptr_t FN_PUSH16       = 0x6F66A0;
static const uintptr_t SITE_BUILD      = 0x6F01B9;  // lea esi,[edi+0x104]  (8D B7 04 01 00 00)
static const uintptr_t SITE_BUILD_RET  = 0x6F01BF;
static const uintptr_t SITE_UPDATE     = 0x6E867A;  // mov ebp,[esi+0x18C]  (8B AE 8C 01 00 00)
static const uintptr_t SITE_UPDATE_RET = 0x6E8680;
static const uintptr_t FN_QUEUE_INSERT = 0x6EC390;  // vector<entry>::insert(pos, const entry&), thiscall, ret 8
static const uintptr_t CONST_HALF      = 0x1471064; // 0.5f
static const uintptr_t CONST_TWO       = 0x1470F1C; // 2.0f

static uintptr_t g_delta = 0;
static inline uintptr_t A(uintptr_t va) { return va + g_delta; }

// ------------------------------------------------------------------ side lists
struct Side {
    uintptr_t r = 0;
    std::vector<uint32_t> list;
    std::vector<uint8_t> member;   // member[idx] = 1 while idx is in list
};
static Side g_side[8];
static CRITICAL_SECTION g_lock;
static volatile LONG g_adds = 0, g_drops = 0, g_queued = 0;

static Side* GetSide(uintptr_t r, bool create)
{
    for (Side& s : g_side) if (s.r == r) return &s;
    if (!create) return nullptr;
    for (Side& s : g_side) if (!s.r) { s.r = r; return &s; }
    return nullptr;   // more than 8 renderers with huge pools - never seen
}

static inline uint8_t* PoolBase(uintptr_t r) { return *(uint8_t**)(r + 0x48); }
static inline uint32_t PoolCount(uintptr_t r) { return (uint32_t)((*(uintptr_t*)(r + 0x4C) - *(uintptr_t*)(r + 0x48)) / 0x70); }
static inline float F(const uint8_t* d, int off) { return *(const float*)(d + off); }

extern "C" void __cdecl SideAdd(uintptr_t r, uint32_t idx)
{
    EnterCriticalSection(&g_lock);
    Side* s = GetSide(r, true);
    if (s) {
        if (s->member.size() <= idx) s->member.resize(idx + 1024, 0);
        if (!s->member[idx]) { s->member[idx] = 1; s->list.push_back(idx); InterlockedIncrement(&g_adds); }
    }
    LeaveCriticalSection(&g_lock);
}

typedef void(__thiscall* QueueInsert_t)(void* vec, void* pos, const void* entry);

// Diagnostics: every renderer the queue builder ran for in the last status period.
static uintptr_t g_seenR[16];

static void NoteRenderer(uintptr_t r)
{
    for (uintptr_t& x : g_seenR) { if (x == r) return; if (!x) { x = r; return; } }
}

// Sizes of both drawable pools and their uint16 visible lists for renderer r (0 on bad memory).
static bool RendererSizes(uintptr_t r, unsigned v[4])
{
    __try {
        uintptr_t* p = (uintptr_t*)r;
        v[0] = (unsigned)((p[0x4C / 4] - p[0x48 / 4]) / 0x70);    // pool A
        v[1] = (unsigned)((p[0x60 / 4] - p[0x5C / 4]) / 2);       // visible list A
        v[2] = (unsigned)((p[0x178 / 4] - p[0x174 / 4]) / 0x70);  // pool B
        v[3] = (unsigned)((p[0x18C / 4] - p[0x188 / 4]) / 2);     // visible list B
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

// Same per-drawable work as the game's loop at 0x6F0002..0x6F0163, for side-list indices.
extern "C" void __cdecl SideBuild(uintptr_t r, const float* cam)
{
    EnterCriticalSection(&g_lock);
    NoteRenderer(r);
    Side* s = GetSide(r, false);
    if (s && !s->list.empty()) {
        const float h = *(const float*)A(CONST_HALF), two = *(const float*)A(CONST_TWO);
        QueueInsert_t insert = (QueueInsert_t)A(FN_QUEUE_INSERT);
        uint8_t* pool = PoolBase(r);
        uint32_t n = PoolCount(r);
        size_t out = 0;
        for (size_t i = 0; i < s->list.size(); ++i) {
            uint32_t idx = s->list[i];
            if (idx >= n) { s->member[idx] = 0; InterlockedIncrement(&g_drops); continue; }
            uint8_t* d = pool + (size_t)idx * 0x70;
            if (d[0x48] == 0) { d[0x49] = 0; s->member[idx] = 0; InterlockedIncrement(&g_drops); continue; }

            float dx = (F(d, 0x30) + F(d, 0x3C)) * h - cam[0];
            float dz = (F(d, 0x44) + F(d, 0x38)) * h - cam[2];
            float dy = (F(d, 0x40) + F(d, 0x34)) * h - cam[1];
            float dist = (dz * dz + dy * dy) + dx * dx;
            float R = F(d, 0x18);
            float kf = (dist * two + R) * R + dist;

            uint8_t layer = d[0x13];
            if (layer < 4) {
                uint32_t bits; memcpy(&bits, &kf, 4);
                uint32_t a = (bits | 0x8000000Fu) ^ (uint32_t)((int32_t)bits >> 31);
                uint32_t c = ((uint32_t)((int32_t)*(int16_t*)(d + 0x14) - 8) & 0xFu) << 28;
                uint32_t entry[2] = { (a >> 4) + c, (uint32_t)(uintptr_t)d };
                uint8_t* vec = (uint8_t*)(r + 0x104 + layer * 20);
                uint32_t* end = *(uint32_t**)(vec + 4);
                uint32_t* cap = *(uint32_t**)(vec + 8);
                if (end < cap) {
                    *(uint32_t**)(vec + 4) = end + 2;
                    if (end) { end[0] = entry[0]; end[1] = entry[1]; }
                } else {
                    insert(vec, end, entry);
                }
                InterlockedIncrement(&g_queued);
            }
            uint8_t fl = d[0x12];
            if (layer > 0) *(uint8_t*)(r + 0x357 + layer) = (fl & 0x20) ? 1 : 0;

            s->list[out++] = idx;
        }
        s->list.resize(out);
    }
    LeaveCriticalSection(&g_lock);
}

typedef int(__thiscall* Update_t)(void* obj, float one, const float* center);

// Same work as the game's loop at 0x6E8603..0x6E8678 (fills drawable+0x68), for side-list indices.
extern "C" void __cdecl SideUpdate(uintptr_t r)
{
    void* obj = *(void**)(r + 0x1E0);
    if (!obj) return;
    EnterCriticalSection(&g_lock);
    Side* s = GetSide(r, false);
    if (s && !s->list.empty()) {
        const float h = *(const float*)A(CONST_HALF);
        Update_t fn = (Update_t)(*(void***)obj)[0x18 / 4];
        uint8_t* pool = PoolBase(r);
        uint32_t n = PoolCount(r);
        for (uint32_t idx : s->list) {
            if (idx >= n) continue;
            uint8_t* d = pool + (size_t)idx * 0x70;
            if (d[0x48] == 0) continue;
            float c[3] = { (F(d, 0x30) + F(d, 0x3C)) * h, (F(d, 0x40) + F(d, 0x34)) * h, (F(d, 0x44) + F(d, 0x38)) * h };
            *(int*)(d + 0x68) = fn(obj, 1.0f, c);
        }
    }
    LeaveCriticalSection(&g_lock);
}

// ------------------------------------------------------------------ asm stubs
extern "C" {
    uintptr_t g_origPush16 = 0, g_buildRet = 0, g_updateRet = 0, g_pHalf = 0;
}

// At 0x6ED1FD: ecx = &r->visibleList, [esp] = ret, [esp+4] = &uint16 value, ebx = full index, edi = r.
__declspec(naked) static void PushHook()
{
    __asm {
        cmp ebx, 0xFFFF
        ja big
        jmp dword ptr [g_origPush16]
    big:
        pushad
        push ebx
        push edi
        call SideAdd
        add esp, 8
        popad
        ret 4
    }
}

// At 0x6F01B9: edi = r, camera position at [esp+0x24]. Re-run displaced `lea esi,[edi+0x104]`.
__declspec(naked) static void BuildHook()
{
    __asm {
        pushad
        lea eax, [esp + 32 + 0x24]
        push eax
        push edi
        call SideBuild
        add esp, 8
        popad
        lea esi, [edi + 0x104]
        jmp dword ptr [g_buildRet]
    }
}

// At 0x6E867A: esi = r. xmm0 must hold 0.5f afterwards (the next loop relies on it).
__declspec(naked) static void UpdateHook()
{
    __asm {
        pushad
        push esi
        call SideUpdate
        add esp, 4
        mov eax, dword ptr [g_pHalf]
        movss xmm0, dword ptr [eax]
        popad
        mov ebp, dword ptr [esi + 0x18C]
        jmp dword ptr [g_updateRet]
    }
}

// ------------------------------------------------------------------ diagnostics: empire lines
// Counting-only hooks on the galaxy "empireLines" pass, to find where lines get lost.
//   call @0xFEB9A4 -> 0xFEB510  one empire's lines
//   call @0xFEB738 -> 0xFEB120  one line (star link) attempted
//   call @0xFEB1FA -> 0x6DDE90  a line actually sent to the batch renderer
//   call @0x6DDAAA -> 0x11F3620 batch vertex-buffer Lock (NULL = batch silently dropped)
extern "C" {
    volatile LONG g_lnEmpire = 0, g_lnTry = 0, g_lnSent = 0, g_vbLock = 0, g_vbFail = 0;
    volatile LONG g_lnLayer = 0, g_lnLayer17 = 0;
    uintptr_t g_oLnEmpire = 0, g_oLnTry = 0, g_oLnSent = 0, g_oVbLock = 0, g_oLnLayer = 0;
}
// vtable slot @0x14948B0 -> 0xFEB770: the empire-lines render-layer callback (arg2 = layer, 0x17 draws)
__declspec(naked) static void LnLayerHook()
{
    __asm {
        inc dword ptr [g_lnLayer]
        cmp dword ptr [esp + 8], 0x17
        jne notlayer
        inc dword ptr [g_lnLayer17]
    notlayer:
        jmp dword ptr [g_oLnLayer]
    }
}
__declspec(naked) static void LnEmpireHook()
{
    __asm {
        inc dword ptr [g_lnEmpire]
        jmp dword ptr [g_oLnEmpire]
    }
}
__declspec(naked) static void LnTryHook()
{
    __asm {
        inc dword ptr [g_lnTry]
        jmp dword ptr [g_oLnTry]
    }
}
__declspec(naked) static void LnSentHook()
{
    __asm {
        inc dword ptr [g_lnSent]
        jmp dword ptr [g_oLnSent]
    }
}
__declspec(naked) static void VbLockHook()
{
    __asm {
        push dword ptr [esp + 12]
        push dword ptr [esp + 12]
        push dword ptr [esp + 12]
        call dword ptr [g_oVbLock]
        inc dword ptr [g_vbLock]
        test eax, eax
        jnz ok
        inc dword ptr [g_vbFail]
    ok:
        ret 12
    }
}

static bool Redirect(uintptr_t site, uintptr_t target, void* hook, uintptr_t* orig)
{
    const uint8_t* p = (const uint8_t*)A(site);
    if (p[0] != 0xE8 || (uintptr_t)(p + 5 + *(const int32_t*)(p + 1)) != A(target)) {
        Log("  hook @%08X not installed: bytes there are %02X %02X %02X %02X %02X (call target %08X, expected %08X)",
            (unsigned)site, p[0], p[1], p[2], p[3], p[4],
            (unsigned)((uintptr_t)(p + 5 + *(const int32_t*)(p + 1)) - g_delta), (unsigned)target);
        return false;
    }
    *orig = A(target);
    int32_t rel = (int32_t)((uintptr_t)hook - (A(site) + 5));
    return WriteMem((void*)(A(site) + 1), &rel, 4);
}

static long VecCount4(uintptr_t vec)
{
    __try {
        uintptr_t b = *(uintptr_t*)A(vec), e = *(uintptr_t*)A(vec + 4);
        return e >= b ? (long)((e - b) / 4) : -1;
    } __except (EXCEPTION_EXECUTE_HANDLER) { return -1; }
}

// ------------------------------------------------------------------ install
static bool Match(uintptr_t va, const char* hex)
{
    const uint8_t* p = (const uint8_t*)A(va);
    for (size_t i = 0; hex[i * 2]; ++i) {
        unsigned b; sscanf_s(hex + i * 2, "%2x", &b);
        if (p[i] != (uint8_t)b) return false;
    }
    return true;
}

static bool CallTargets(uintptr_t site, uintptr_t target)
{
    const uint8_t* p = (const uint8_t*)A(site);
    return p[0] == 0xE8 && (uintptr_t)(p + 5 + *(const int32_t*)(p + 1)) == A(target);
}

static bool PatchJmp(uintptr_t site, void* hook, size_t len)
{
    uint8_t buf[8] = { 0xE9 };
    int32_t rel = (int32_t)((uintptr_t)hook - (A(site) + 5));
    memcpy(buf + 1, &rel, 4);
    for (size_t i = 5; i < len; ++i) buf[i] = 0x90;
    return WriteMem((void*)A(site), buf, len);
}

static bool CodeReady()
{
    return CallTargets(SITE_PUSH, FN_PUSH16) && Match(SITE_BUILD, "8DB704010000") && Match(SITE_UPDATE, "8BAE8C010000");
}

static DWORD WINAPI InstallThread(LPVOID)
{
    g_delta = (uintptr_t)GetModuleHandleA(nullptr) - IMAGEBASE;
    Log("empire_fix loaded, exe base %08X", (unsigned)(IMAGEBASE + g_delta));

    bool ready = false;
    for (int i = 0; i < 12000 && !ready; ++i) { ready = CodeReady(); if (!ready) Sleep(10); }   // wait for SteamStub
    if (!ready) { Log("NOT installed: game code did not match (different SporeApp.exe version?). Game runs unmodified."); return 0; }

    // Extra sanity checks on the surrounding code before touching anything.
    bool ok = Match(0x6ED1EE, "0FB7C3") && Match(0x6ED1F6, "8D4F5C") && Match(0x6F0004, "0FB73450")
           && Match(0x6E8606, "0FB73C59") && CallTargets(0x6F00FA, FN_QUEUE_INSERT);
    if (!ok) { Log("NOT installed: surrounding code check failed. Game runs unmodified."); return 0; }

    g_origPush16 = A(FN_PUSH16);
    g_buildRet = A(SITE_BUILD_RET);
    g_updateRet = A(SITE_UPDATE_RET);
    g_pHalf = A(CONST_HALF);

    // Order: readers first, then the writer, so nothing is ever pushed that nobody reads.
    bool b = PatchJmp(SITE_BUILD, (void*)&BuildHook, 6);
    bool u = PatchJmp(SITE_UPDATE, (void*)&UpdateHook, 6);
    int32_t rel = (int32_t)((uintptr_t)&PushHook - (A(SITE_PUSH) + 5));
    bool p = b && u && WriteMem((void*)(A(SITE_PUSH) + 1), &rel, 4);
    Log("patches: build %d update %d push %d -> %s", b, u, p, (b && u && p) ? "FIX ACTIVE" : "FAILED");

    if (LINE_DIAGNOSTICS) {
    bool d1 = Redirect(0xFEB9A4, 0xFEB510, (void*)&LnEmpireHook, &g_oLnEmpire);
    bool d2 = Redirect(0xFEB738, 0xFEB120, (void*)&LnTryHook, &g_oLnTry);
    bool d3 = Redirect(0xFEB1FA, 0x6DDE90, (void*)&LnSentHook, &g_oLnSent);
    bool d4 = Redirect(0x6DDAAA, 0x11F3620, (void*)&VbLockHook, &g_oVbLock);
    bool d0 = false;
    {
        uintptr_t* slot = (uintptr_t*)A(0x14948B0);
        if (*slot == A(0xFEB770)) {
            g_oLnLayer = *slot;
            uintptr_t h = (uintptr_t)&LnLayerHook;
            d0 = WriteMem(slot, &h, 4);
        } else {
            Log("  layer vtable slot holds %08X, expected %08X", (unsigned)(*slot - g_delta), 0xFEB770u);
        }
    }
    Log("line diagnostics: layer %d, empire %d, link %d, sent %d, vblock %d", d0, d1, d2, d3, d4);
    }

    for (;;) {
        Sleep(10000);
        EnterCriticalSection(&g_lock);
        char buf[512]; int o = 0;
        for (Side& s : g_side)
            if (s.r) o += sprintf_s(buf + o, sizeof(buf) - o, " [pool %u, side list %u]", PoolCount(s.r), (unsigned)s.list.size());
        uintptr_t seen[16];
        memcpy(seen, g_seenR, sizeof(seen));
        memset(g_seenR, 0, sizeof(g_seenR));
        LeaveCriticalSection(&g_lock);
        char rb[1024]; int ro = 0;
        for (uintptr_t r : seen) {
            unsigned v[4];
            if (r && RendererSizes(r, v))
                ro += sprintf_s(rb + ro, sizeof(rb) - ro, " %08X:A%u/%u B%u/%u%s", (unsigned)r, v[0], v[1], v[2], v[3],
                                (v[0] > 65536 || v[2] > 65536) ? "!" : "");
        }
        if (ro) Log("renderers (poolA/visibleA poolB/visibleB, ! = over 65536):%s", rb);
        if (LINE_DIAGNOSTICS) Log("lines (10 s): layer calls %ld (layer 0x17: %ld), empires %ld, links tried %ld, lines sent %ld | "
            "batch locks %ld, FAILED %ld | lines query stars %ld, empires %ld",
            InterlockedExchange(&g_lnLayer, 0), InterlockedExchange(&g_lnLayer17, 0),
            InterlockedExchange(&g_lnEmpire, 0), InterlockedExchange(&g_lnTry, 0), InterlockedExchange(&g_lnSent, 0),
            InterlockedExchange(&g_vbLock, 0), InterlockedExchange(&g_vbFail, 0),
            VecCount4(0x16DABFC), VecCount4(0x16DABE4));
        Log("status:%s  adds %ld drops %ld queued %ld (last 10 s)", o ? buf : " no item past 65535 yet",
            InterlockedExchange(&g_adds, 0), InterlockedExchange(&g_drops, 0), InterlockedExchange(&g_queued, 0));
    }
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(inst);
        InitializeCriticalSection(&g_lock);
        GetModuleFileNameA(inst, g_logPath, MAX_PATH);
        char* slash = strrchr(g_logPath, '\\');
        strcpy_s(slash ? slash + 1 : g_logPath, MAX_PATH - (slash ? (slash + 1 - g_logPath) : 0), "empire_fix.log");
        CreateThread(nullptr, 0, InstallThread, nullptr, 0, nullptr);
    }
    return TRUE;
}
