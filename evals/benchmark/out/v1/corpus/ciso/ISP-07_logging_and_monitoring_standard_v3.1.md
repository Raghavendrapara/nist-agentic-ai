# ISP-07 Logging and Monitoring Standard

| Document control | |
|---|---|
| Document ID | ISP-07 |
| Version | 3.1 |
| Status | Approved |
| Owner | SOC Manager |
| Approved | 2026-01-20, Technology Risk Committee |
| Classification | Internal |

## 1 Purpose and scope

This standard defines what is logged, how logs are protected and how long they are kept. This standard applies to all Meridian Financial Group information systems, including systems operated by third parties on Meridian's behalf, and to all employees, contractors and service providers who use them. Exceptions require a documented risk acceptance approved by the Chief Information Security Officer (CISO).

## 2 Events to be logged

Authentication, privileged actions, configuration changes and access to customer data.

## 3 Log protection

Logs are write-protected and access to them is restricted to security operations.

## 4 Monitoring

Security-relevant events are forwarded to the central SIEM and monitored continuously.

## 5 Retention

Retention periods balance investigation needs and storage cost.

### 5.1 Retention period

Security-relevant logs must be retained for at least 365 days, either at source or in the central SIEM.

## Revision history

| Version | Date | Change |
|---|---|---|
| 3.0 | 2025-05-02 | SIEM forwarding made mandatory for production systems |
| 3.1 | 2026-01-20 | Retention period increased to 365 days |
