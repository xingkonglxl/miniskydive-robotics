// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
package main

import (
	"flag"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"miniskydive/launcher"
)

func showWindowsError(msg string) {
	safe := strings.ReplaceAll(strings.ReplaceAll(msg, "\r", " "), "\n", " ")
	safe = strings.ReplaceAll(safe, "'", "''")
	ps := `Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show('` + safe + `', 'MiniSkydive', 'OK', 'Error')`
	_ = exec.Command("powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps).Run()
}

func main() {
	phone := flag.Bool("phone", false, "Start MiniSkydive targeting Android Phone over ADB")
	port := flag.Int("port", launcher.DefaultPort, "Local MiniSkydive brain port")
	live := flag.Bool("live", false, "Allow real desktop actions (default: rehearsal)")
	dryRun := flag.Bool("dry-run", false, "Explicitly disable real desktop actions")
	flag.Parse()
	if *live && *dryRun {
		showWindowsError("Choose only one of --dry-run or --live.")
		os.Exit(2)
	}

	exePath, err := os.Executable()
	if err != nil {
		showWindowsError("Unable to locate MiniSkydive executable path.")
		os.Exit(1)
	}
	rootDir := filepath.Dir(exePath)
	if err := launcher.LaunchApp(rootDir, *phone, *port, *live); err != nil {
		showWindowsError("MiniSkydive launch error: " + err.Error())
		os.Exit(1)
	}
}
