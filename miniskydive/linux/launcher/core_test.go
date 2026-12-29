// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
package linuxlauncher

import (
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestBuildBrainAndClientArgsLinux(t *testing.T) {
	b := BuildBrainArgs("/opt/MiniSkydive", "linux", 8790, false)
	if len(b) != 12 || b[6] != "linux" || b[7] != "--dry-run" || b[11] != "8790" {
		t.Fatalf("unexpected Linux brain args: %#v", b)
	}
	if live := BuildBrainArgs("/opt/MiniSkydive", "linux", 8790, true); live[7] != "--live" {
		t.Fatalf("expected explicit live mode: %#v", live)
	}
	if defaulted := BuildBrainArgs("/opt/MiniSkydive", "", 8790, false); defaulted[6] != "linux" {
		t.Fatalf("expected Linux brain target fallback: %#v", defaulted)
	}
	cShared := BuildClientArgs("/opt/MiniSkydive", 8790, false, false, "", false)
	if len(cShared) != 3 || cShared[2] != "ws://127.0.0.1:8790/v1/session" {
		t.Fatalf("unexpected shared client args: %#v", cShared)
	}
	cOwned := BuildClientArgs("/opt/MiniSkydive", 8790, true, true, "", false)
	if len(cOwned) != 5 || cOwned[3] != "--owns-backend" || cOwned[4] != "--fresh-backend" {
		t.Fatalf("unexpected owned client args: %#v", cOwned)
	}
	cPhone := BuildClientArgs("/opt/MiniSkydive", 8790, false, true, "android", false)
	if len(cPhone) != 6 || cPhone[3] != "--fresh-backend" || cPhone[4] != "--target" || cPhone[5] != "android" {
		t.Fatalf("unexpected phone client args: %#v", cPhone)
	}
	if live := BuildClientArgs("/opt/MiniSkydive", 8790, true, true, "", true); live[len(live)-1] != "--live" {
		t.Fatalf("expected explicit live client args: %#v", live)
	}
	cPhoneLive := BuildClientArgs("/opt/MiniSkydive", 8790, false, true, "android", true)
	if cPhoneLive[len(cPhoneLive)-1] != "--live" || cPhoneLive[4] != "--target" || cPhoneLive[5] != "android" {
		t.Fatalf("expected explicit phone live client args: %#v", cPhoneLive)
	}
}

func TestReadLogTailLinux(t *testing.T) {
	logPath := filepath.Join(t.TempDir(), "brain.log")
	_ = os.WriteFile(logPath, []byte("booting...\nRuntimeError: bind failed\n"), 0o644)
	if got := ReadLogTail(logPath, 28); got != "RuntimeError: bind failed" {
		t.Fatalf("unexpected tail: %q", got)
	}
}

func TestLaunchAppAlwaysRunsRuntimeBootstrap(t *testing.T) {
	rootDir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(rootDir, "runtime"), 0o700); err != nil {
		t.Fatal(err)
	}
	bootstrap := filepath.Join(rootDir, "runtime", "bootstrap.sh")
	marker := filepath.Join(rootDir, "bootstrap-ran")
	if err := os.WriteFile(bootstrap, []byte("#!/bin/bash\n: > bootstrap-ran\n"), 0o700); err != nil {
		t.Fatal(err)
	}

	py := filepath.Join(rootDir, ".venv", "bin", "python")
	if err := os.MkdirAll(filepath.Dir(py), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(py, []byte("#!/bin/sh\nexit 0\n"), 0o700); err != nil {
		t.Fatal(err)
	}
	// Even a pre-existing ready stamp must not bypass bootstrap validation.
	if err := os.WriteFile(filepath.Join(rootDir, ".venv", ".miniskydive_linux_ready"), []byte("ready\n"), 0o600); err != nil {
		t.Fatal(err)
	}

	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(`{"state":"idle","session_id":"test","uptime_s":0.1,"active_sessions":0}`))
	}))
	defer srv.Close()
	port := srv.Listener.Addr().(*net.TCPAddr).Port

	if err := LaunchApp(rootDir, false, port, false); err != nil {
		t.Fatalf("LaunchApp failed: %v", err)
	}
	if _, err := os.Stat(marker); err != nil {
		t.Fatalf("bootstrap was not invoked despite existing ready stamp: %v", err)
	}
}
