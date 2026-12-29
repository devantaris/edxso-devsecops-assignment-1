from prometheus_client import Counter, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "api_http_requests_total",
    "Total HTTP requests served by the API",
    ["method", "route", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "api_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

AUTH_FAILURES_TOTAL = Counter(
    "api_auth_failures_total",
    "Authentication and authorization failures",
    ["reason"],
)

GENERATE_REQUESTS_TOTAL = Counter(
    "api_generate_requests_total",
    "Video generation job submission outcomes",
    ["outcome"],  # accepted, replayed, insufficient_credits, conflict, broker_fallback
)

SIGNUPS_TOTAL = Counter(
    "api_signups_total",
    "Successful user sign-ups",
)

CLIENT_TELEMETRY_ERRORS_TOTAL = Counter(
    "api_client_telemetry_errors_total",
    "Frontend client errors reported via beacon",
    ["kind"],
)
