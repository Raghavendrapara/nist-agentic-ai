# ISP-04 Access Control Standard

| Document control | |
|---|---|
| Document ID | ISP-04 |
| Version | 3.2 |
| Status | Approved |
| Owner | Chief Information Security Officer |
| Approved | 2026-02-10, Technology Risk Committee |
| Classification | Internal |

## 1 Purpose and scope

This standard sets minimum requirements for identifying, authenticating and authorising access to Meridian information systems. This standard applies to all Meridian Financial Group information systems, including systems operated by third parties on Meridian's behalf, and to all employees, contractors and service providers who use them. Exceptions require a documented risk acceptance approved by the Chief Information Security Officer (CISO).

## 2 Identification

Identities are issued and managed through the corporate identity provider.

### 2.1 Unique identification

Every user must be uniquely identified and authenticated before accessing any Meridian system. Shared or generic interactive accounts are prohibited. Service accounts must be registered as such and may not be used interactively.

### 2.2 Service accounts

Service accounts are owned by a named system owner and reviewed quarterly.

## 3 Authentication

Authentication strength is determined by the privilege of the account.

### 3.1 Privileged access

Multi-factor authentication is required for all privileged access to production systems, including application administration consoles, database administration tools and cloud management consoles, regardless of network location.

### 3.2 Passwords

Passwords must be at least 14 characters and are checked against known-compromised lists.

## 4 Account lifecycle

Accounts are provisioned on approved request and removed when no longer required.

### 4.1 Joiners and movers

Access is granted on approved request and adjusted within 5 business days of a role change.

### 4.2 Leavers

Accounts of leavers are disabled on the last working day.

### 4.3 Inactive accounts

Accounts that have not been used for 90 days must be disabled within 24 hours of reaching that threshold.

## 5 Access reviews

System owners review user and privileged access quarterly and record the outcome.

## Revision history

| Version | Date | Change |
|---|---|---|
| 3.0 | 2024-03-01 | Restructured for NIST CSF 2.0 alignment |
| 3.1 | 2025-01-15 | Cloud management consoles added to privileged access scope |
| 3.2 | 2026-02-10 | Inactive-account threshold clarified |
