// Load test for POST /v1/runs. Each iteration uses a fresh Idempotency-Key,
// so every request does the full insert: one run row and one outbox row.
import http from 'k6/http';
import { check } from 'k6';

export const options = {
  scenarios: {
    submit: {
      executor: 'constant-arrival-rate',
      rate: 20,
      timeUnit: '1s',
      duration: '60s',
      preAllocatedVUs: 20,
      maxVUs: 100,
    },
  },
  thresholds: {
    // SLO: 95% of submissions return within 300ms and fewer than 1% fail.
    http_req_duration: ['p(95)<300'],
    http_req_failed: ['rate<0.01'],
  },
};

const url = 'http://submit-api.platform.svc/v1/runs';

export default function () {
  const response = http.post(url, JSON.stringify({ epochs: 1 }), {
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${__ENV.TRAINING_KEY}`,
      'Idempotency-Key': `lt-${__VU}-${__ITER}`,
    },
  });
  check(response, { 'accepted': (r) => r.status === 202 });
}
