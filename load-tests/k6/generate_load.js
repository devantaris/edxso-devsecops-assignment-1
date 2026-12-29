import http from "k6/http";
import { check, sleep } from "k6";
import { Trend, Counter } from "k6/metrics";

const BASE_URL = __ENV.BASE_URL || "http://host.docker.internal:8080";
const DEMO_PASSWORD = __ENV.DEMO_USER_PASSWORD || "";
const SIM_DURATION_SEC = parseInt(__ENV.SIM_DURATION_SEC || "30", 10);
const POLL_INTERVAL_SEC = parseInt(__ENV.POLL_INTERVAL_SEC || "3", 10);

const generateDuration = new Trend("generate_post_duration_ms", true);
const jobE2eDuration = new Trend("job_end_to_end_duration_ms", true);
const jobsSucceeded = new Counter("jobs_succeeded_total");
const jobsFailed = new Counter("jobs_failed_total");

export const options = {
  scenarios: {
    fifty_concurrent_creators: {
      executor: "per-vu-iterations",
      vus: 50,
      iterations: 1,
      maxDuration: "25m",
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    generate_post_duration_ms: ["p(95)<2000"],
  },
};

export default function () {
  if (!DEMO_PASSWORD) {
    throw new Error("DEMO_USER_PASSWORD env var is required");
  }

  const vuPad = String(__VU).padStart(2, "0");
  const email = `loadtest-${vuPad}@fictional.edxso.demo`;

  // 1. Authenticate as dedicated fictional user
  const loginRes = http.post(
    `${BASE_URL}/api/auth/login`,
    JSON.stringify({ email, password: DEMO_PASSWORD }),
    { headers: { "Content-Type": "application/json" } }
  );
  check(loginRes, {
    "login returned 200": (r) => r.status === 200,
  });
  if (loginRes.status !== 200) {
    jobsFailed.add(1);
    return;
  }
  const token = loginRes.json("access_token");

  // 2. Submit async video generation job
  const idemKey = `k6-${__ENV.TEST_RUN_ID || "run"}-vu-${__VU}-${Date.now()}`;
  const jobStart = Date.now();
  const genRes = http.post(
    `${BASE_URL}/api/generate`,
    JSON.stringify({
      product_name: `EDXSO Load Test Program VU-${vuPad}`,
      target_audience: "K-12 School Leaders",
      prompt: "Concurrent 50-user load verification for async queue and credit reserve.",
      simulated_duration_sec: SIM_DURATION_SEC,
      simulate_fail_times: 0,
    }),
    {
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
        "Idempotency-Key": idemKey,
      },
    }
  );
  generateDuration.add(genRes.timings.duration);

  const accepted = check(genRes, {
    "generate returned 202": (r) => r.status === 202,
    "job_id present": (r) => Boolean(r.json("job_id")),
  });
  if (!accepted) {
    jobsFailed.add(1);
    return;
  }

  const jobId = genRes.json("job_id");

  // 3. Poll GET /api/jobs/{id} until terminal state
  for (;;) {
    sleep(POLL_INTERVAL_SEC);
    const pollRes = http.get(`${BASE_URL}/api/jobs/${jobId}`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (pollRes.status !== 200) {
      continue;
    }
    const status = pollRes.json("status");
    if (status === "succeeded") {
      jobsSucceeded.add(1);
      jobE2eDuration.add(Date.now() - jobStart);
      break;
    }
    if (status === "failed") {
      jobsFailed.add(1);
      jobE2eDuration.add(Date.now() - jobStart);
      break;
    }
  }
}
