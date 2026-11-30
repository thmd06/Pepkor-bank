# PepkorBank authentication

## Register or enrol an existing account

Register with your name, email address, mobile number and password. A South African number such as `0821234567` is stored as `+27821234567` after verification. International numbers use a leading country code. Email registration supports public providers and custom domains. A delivered and verified code establishes access to a contact.

The contact page tracks progress and allows corrections to unverified details. It uses a short-lived server-side registration context tied to the password, so verification does not require entering that password again. The same page is presented to a legacy user with missing verification after a successful password check.

## Sign in

Use the single identifier field with your verified email or phone and password. Both identifiers share the same account-based lockout. Ordinary customers start with sign-in verification off. Security settings let customers choose email, SMS or off. Staff sign-ins always require a verified contact code.

With a second step enabled, login enters a short-lived pending state. The code goes to the chosen contact and creates an authenticated session only after verification. Django rotates the session and records the browser and approximate network address. Use **Security** to review or revoke signed-in sessions.

## Move from a previous authenticator

Enter your password and present your existing authenticator proof. A previously issued, unused recovery code can also prove the legacy factor for this one-time migration. Verify any missing contact, choose a reachable verified email address or phone, then confirm its code. The old encrypted seed and recovery codes are retired only after the replacement works. Users who have lost both prior proofs need supervised account recovery with verified identity. Contact ownership alone cannot clear the previous factor.

## Recovery and changes

**Forgot password?** sends a recovery code to the verified contact you entered. The same screen is shown for unavailable contacts. A reset validates the new password, consumes the recovery code, and revokes browser sessions. It preserves the selected sign-in method.

Changing the preferred method, verified email or phone, or transaction PIN requires the password and a code to an existing verified contact. Contact replacements also require proof of the new contact. A successful change notifies the previous verified email and signs out other browser sessions. Money movements authenticate with their existing transaction PIN.
