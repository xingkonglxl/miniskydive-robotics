// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
package launcher

import (
	"archive/zip"
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func makeZip(t *testing.T, entries map[string]string) []byte {
	t.Helper()
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for name, body := range entries {
		w, err := zw.Create(name)
		if err != nil {
			t.Fatalf("create zip entry %s: %v", name, err)
		}
		if _, err := w.Write([]byte(body)); err != nil {
			t.Fatalf("write zip entry %s: %v", name, err)
		}
	}
	if err := zw.Close(); err != nil {
		t.Fatalf("close zip: %v", err)
	}
	return buf.Bytes()
}

func TestExtractZipSafelyAndStripPrefix(t *testing.T) {
	raw := makeZip(t, map[string]string{
		"MiniSkydive-Windows/config.toml":                "[server]\nport = 8790\n",
		"MiniSkydive-Windows/windows/miniskydive_win.py": "print('ok')\n",
		"MiniSkydive-Windows/MiniSkydive.exe":            "MZ-fake",
	})
	dest := t.TempDir()
	n, err := ExtractZipSafely(raw, dest, "MiniSkydive-Windows/")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if n != 3 {
		t.Fatalf("expected 3 extracted files, got %d", n)
	}
	data, err := os.ReadFile(filepath.Join(dest, "windows", "miniskydive_win.py"))
	if err != nil || string(data) != "print('ok')\n" {
		t.Fatalf("extracted file mismatch: %v / %q", err, string(data))
	}
}

func TestExtractZipRejectsZipSlip(t *testing.T) {
	evil := makeZip(t, map[string]string{
		"MiniSkydive-Windows/../../evil.bat": "del *.*",
	})
	dest := t.TempDir()
	if _, err := ExtractZipSafely(evil, dest, "MiniSkydive-Windows/"); err == nil {
		t.Fatal("expected zip-slip path traversal to be rejected")
	}
}

func TestBuildBrainAndClientArgs(t *testing.T) {
	bArgs := BuildBrainArgs(`C:\MiniSkydive`, "android", 8790, false)
	if len(bArgs) != 12 || bArgs[6] != "android" || bArgs[7] != "--dry-run" || bArgs[11] != "8790" {
		t.Fatalf("unexpected brain args: %#v", bArgs)
	}
	if live := BuildBrainArgs(`C:\MiniSkydive`, "android", 8790, true); live[7] != "--live" {
		t.Fatalf("expected explicit live mode: %#v", live)
	}
	if defaulted := BuildBrainArgs(`C:\MiniSkydive`, "", 8790, false); defaulted[6] != "windows" {
		t.Fatalf("expected Windows brain target fallback: %#v", defaulted)
	}
	cArgsShared := BuildClientArgs(`C:\MiniSkydive`, 8790, false, false, "", false)
	if len(cArgsShared) != 3 || cArgsShared[2] != "ws://127.0.0.1:8790/v1/session" {
		t.Fatalf("unexpected shared client args: %#v", cArgsShared)
	}
	cArgsOwned := BuildClientArgs(`C:\MiniSkydive`, 8790, true, true, "", false)
	if len(cArgsOwned) != 5 || cArgsOwned[3] != "--owns-backend" || cArgsOwned[4] != "--fresh-backend" {
		t.Fatalf("unexpected owned client args: %#v", cArgsOwned)
	}
	cArgsPhone := BuildClientArgs(`C:\MiniSkydive`, 8790, false, true, "android", false)
	if len(cArgsPhone) != 6 || cArgsPhone[3] != "--fresh-backend" || cArgsPhone[4] != "--target" || cArgsPhone[5] != "android" {
		t.Fatalf("unexpected phone client args: %#v", cArgsPhone)
	}
	if live := BuildClientArgs(`C:\MiniSkydive`, 8790, true, true, "", true); live[len(live)-1] != "--live" {
		t.Fatalf("expected explicit live client args: %#v", live)
	}
	cPhoneLive := BuildClientArgs(`C:\MiniSkydive`, 8790, false, true, "android", true)
	if cPhoneLive[len(cPhoneLive)-1] != "--live" || cPhoneLive[4] != "--target" || cPhoneLive[5] != "android" {
		t.Fatalf("expected explicit phone live client args: %#v", cPhoneLive)
	}
}

func TestReadLogTail(t *testing.T) {
	logPath := filepath.Join(t.TempDir(), "brain.log")
	if err := os.WriteFile(logPath, []byte("header\nImportError: boom\n"), 0o644); err != nil {
		t.Fatalf("write log: %v", err)
	}
	tail := ReadLogTail(logPath, 20)
	if tail != "ImportError: boom" {
		t.Fatalf("unexpected log tail: %q", tail)
	}
}
