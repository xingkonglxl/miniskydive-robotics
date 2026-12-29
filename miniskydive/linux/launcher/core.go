// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
package linuxlauncher

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"miniskydive/launcher/backend"
)

const DefaultPort = 8790

func BuildBrainArgs(rootDir string, target string, port int, live bool) []string {
	if target == "" {
		target = "linux"
	}
	mode := "--dry-run"
	if live {
		mode = "--live"
	}
	return []string{
		"-m", "skydive_agent.cli", "serve",
		"--config", filepath.Join(rootDir, "config.toml"),
		"--target", target,
		mode,
		"--host", "127.0.0.1",
		"--port", fmt.Sprintf("%d", port),
	}
}

func BuildClientArgs(rootDir string, port int, ownsBackend, freshBackend bool, target string, live bool) []string {
	args := []string{
		filepath.Join(rootDir, "linux", "miniskydive_linux.py"),
		"--url", fmt.Sprintf("ws://127.0.0.1:%d/v1/session", port),
	}
	if ownsBackend {
		args = append(args, "--owns-backend")
	}
	if freshBackend {
		args = append(args, "--fresh-backend")
	}
	if target != "" {
		args = append(args, "--target", target)
	}
	if live {
		args = append(args, "--live")
	}
	return args
}

func ReadLogTail(logPath string, maxBytes int) string {
	if maxBytes <= 0 {
		maxBytes = 600
	}
	data, err := os.ReadFile(logPath)
	if err != nil || len(data) == 0 {
		return ""
	}
	trimmed := bytes.TrimSpace(data)
	if len(trimmed) > maxBytes {
		sub := trimmed[len(trimmed)-maxBytes:]
		if idx := bytes.IndexByte(sub, '\n'); idx >= 0 && idx+1 < len(sub) {
			sub = sub[idx+1:]
		}
		trimmed = sub
	}
	return strings.TrimSpace(string(trimmed))
}

// LaunchApp validates the bundled runtime, ensures the local brain server is
// running, and launches the native Linux companion.
func LaunchApp(rootDir string, phoneMode bool, port int, live bool) error {
	py := filepath.Join(rootDir, ".venv", "bin", "python")
	bootstrap := filepath.Join(rootDir, "runtime", "bootstrap.sh")
	setupCmd := exec.Command("/bin/bash", bootstrap)
	setupCmd.Dir = rootDir
	setupCmd.Stdout = os.Stdout
	setupCmd.Stderr = os.Stderr
	if err := setupCmd.Run(); err != nil {
		return fmt.Errorf("Linux runtime validation/setup failed: %w", err)
	}
	if !fileExists(py) {
		return fmt.Errorf("Linux runtime is missing %s after bootstrap", py)
	}

	logDir := filepath.Join(rootDir, "runs")
	_ = os.MkdirAll(logDir, 0o700)
	brainLogPath := filepath.Join(logDir, "brain.log")

	target := ""
	if phoneMode {
		target = "android"
	}
	pyEnv := append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8", "PYTHONUNBUFFERED=1")
	ready, err := backend.Wait(port, 500*time.Millisecond)
	if err != nil {
		return err
	}
	freshBackend := !ready
	if freshBackend {
		brainCmd := exec.Command(py, BuildBrainArgs(rootDir, target, port, live)...)
		brainCmd.Dir = rootDir
		brainCmd.Env = pyEnv
		var lf *os.File
		if f, err := os.OpenFile(brainLogPath, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o600); err == nil {
			lf = f
			brainCmd.Stdout = lf
			brainCmd.Stderr = lf
		}
		if err := brainCmd.Start(); err != nil {
			if lf != nil {
				_ = lf.Close()
			}
			return fmt.Errorf("failed to start MiniSkydive brain: %w", err)
		}
		if lf != nil {
			_ = lf.Close()
		}
		if ready, err := backend.Wait(port, 30*time.Second); !ready {
			_ = brainCmd.Process.Kill()
			if err != nil {
				return err
			}
			tail := ReadLogTail(brainLogPath, 600)
			if tail != "" {
				return fmt.Errorf("MiniSkydive local runtime did not become ready on 127.0.0.1:%d within 30s.\n\nRecent brain.log:\n%s", port, tail)
			}
			return fmt.Errorf("MiniSkydive local runtime did not become ready on 127.0.0.1:%d within 30s (check %s)", port, brainLogPath)
		}
	}
	ownsBackend := freshBackend && !phoneMode

	if phoneMode {
		if xdgOpen, err := exec.LookPath("xdg-open"); err == nil {
			_ = exec.Command(xdgOpen, fmt.Sprintf("http://127.0.0.1:%d/phone", port)).Start()
		}
	}

	clientCmd := exec.Command(py, BuildClientArgs(rootDir, port, ownsBackend, freshBackend, target, live)...)
	clientCmd.Dir = rootDir
	clientCmd.Env = pyEnv
	if cf, err := os.OpenFile(filepath.Join(logDir, "client.log"), os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o600); err == nil {
		clientCmd.Stdout = cf
		clientCmd.Stderr = cf
		defer cf.Close()
	}
	return clientCmd.Start()
}

func fileExists(p string) bool {
	st, err := os.Stat(p)
	return err == nil && !st.IsDir()
}
