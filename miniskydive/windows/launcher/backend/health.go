// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
// Package backend checks the local MiniSkydive runtime for both native launchers.
package backend

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"runtime"
	"syscall"
	"time"
)

// Wait returns (false, nil) only if the port is free. A failed health check
// on an occupied port must never authorize launching another backend there.
func Wait(port int, timeout time.Duration) (bool, error) {
	url := fmt.Sprintf("http://127.0.0.1:%d/health", port)
	client := &http.Client{
		Timeout:       time.Second,
		Transport:     &http.Transport{DisableKeepAlives: true},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	deadline := time.Now().Add(timeout)
	for {
		resp, err := client.Get(url)
		if err == nil && healthy(resp) {
			return true, nil
		}
		if !time.Now().Before(deadline) {
			// Windows reports WSAECONNREFUSED (10061), not POSIX ECONNREFUSED.
			if errors.Is(err, syscall.ECONNREFUSED) || (runtime.GOOS == "windows" && errors.Is(err, syscall.Errno(10061))) {
				return false, nil
			}
			return false, fmt.Errorf("port %d is unavailable or occupied by a service that is not a ready MiniSkydive backend", port)
		}
		time.Sleep(250 * time.Millisecond)
	}
}

// Match client_safety.probe_backend_port: zero is valid, missing/null is not.
func healthy(resp *http.Response) bool {
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return false
	}
	var health struct {
		SessionID *string  `json:"session_id"`
		Uptime    *float64 `json:"uptime_s"`
		State     *string  `json:"state"`
		Active    *int     `json:"active_sessions"`
	}
	const limit = 64 << 10
	data, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	return err == nil && len(data) <= limit && json.Unmarshal(data, &health) == nil &&
		health.SessionID != nil && health.Uptime != nil && health.State != nil && health.Active != nil
}
