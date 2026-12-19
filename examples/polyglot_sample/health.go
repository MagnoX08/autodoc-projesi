package main

import "fmt"

// HealthStatus `HealthStatus` (struct) tanımı.
type HealthStatus struct {
	Service string
	Healthy bool
}

// FormatHealth `FormatHealth` işlevi (format health).
func FormatHealth(status HealthStatus) string {
	return fmt.Sprintf("%s:%v", status.Service, status.Healthy)
}
