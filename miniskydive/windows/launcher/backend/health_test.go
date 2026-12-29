// Modified from MiG-NJU/MiniSkydive by MiniSkydive Robotics Lab.
package backend

import (
	"net"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

const valid = `{"state":"idle","session_id":"test","uptime_s":0.1,"active_sessions":0,"extra":true}`

func TestWaitForHealth(t *testing.T) {
	var hits atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/health" || hits.Add(1) == 1 {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		_, _ = w.Write([]byte(valid))
	}))
	port := srv.Listener.Addr().(*net.TCPAddr).Port
	ready, err := Wait(port, 2*time.Second)
	srv.Close()
	if !ready || err != nil {
		t.Fatalf("expected ready after temporary failure: %v", err)
	}
	if ready, err := Wait(port, 0); ready || err != nil {
		t.Fatalf("expected a free port, got ready=%v err=%v", ready, err)
	}
}

func TestRejectOccupiedPort(t *testing.T) {
	for _, body := range []string{
		"<html>OK</html>", `{"state":"idle"}`, valid + " trailing",
		`{"state":"idle","session_id":"id","uptime_s":true,"active_sessions":0}`,
		`{"state":"idle","session_id":"id","uptime_s":1,"active_sessions":0.1}`,
		`{"state":"idle","session_id":null,"uptime_s":1,"active_sessions":0}`,
	} {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			_, _ = w.Write([]byte(body))
		}))
		ready, err := Wait(srv.Listener.Addr().(*net.TCPAddr).Port, 0)
		srv.Close()
		if ready || err == nil {
			t.Errorf("expected port conflict for %s", body)
		}
	}
}
