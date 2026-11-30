# ISP-06 Cryptography and Key Management Standard

| Document control | |
|---|---|
| Document ID | ISP-06 |
| Version | 2.1 |
| Status | Approved |
| Owner | Chief Information Security Officer |
| Approved | 2025-11-04, Technology Risk Committee |
| Classification | Internal |

## 1 Purpose and scope

This standard defines how cryptography protects Meridian information. This standard applies to all Meridian Financial Group information systems, including systems operated by third parties on Meridian's behalf, and to all employees, contractors and service providers who use them. Exceptions require a documented risk acceptance approved by the Chief Information Security Officer (CISO).

## 2 Use of cryptography

Only approved algorithms and key lengths may be used.

### 2.1 Approved algorithms

AES-256 for symmetric encryption; RSA-3072 or ECDSA P-256 or stronger for signatures.

### 2.2 Data at rest

Customer, account and transaction data must be encrypted at rest in all production data stores and in all backups and replicas of those stores, using approved algorithms with keys held in the corporate key management service or hardware security modules.

### 2.3 Removable media

Removable media holding internal data must be encrypted.

### 2.4 Data in transit

All network connections carrying Meridian data must use TLS 1.2 or higher. Older protocol versions must be disabled on every endpoint, internal or external.

## 3 Key management

Keys are generated, stored, rotated and destroyed under dual control.

### 3.1 Rotation

Data-encryption keys rotate at least annually.

## Revision history

| Version | Date | Change |
|---|---|---|
| 2.0 | 2024-06-12 | Backup encryption requirement added |
| 2.1 | 2025-11-04 | TLS minimum version applied to internal endpoints |
