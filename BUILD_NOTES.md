# Build notes

- Hourly SOL/USDC Paper Trading Challenge (Dec 25) (`u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc`), deadline 2026-12-27 08:00 Beijing.
- Equal-weight basket, EMA/momentum refill, stop/trailing/take-profit exits; long-only. Vendor SDK copied verbatim from kit.
- Status: NOT submitted; awaiting owner confirmation.
- Checks: py_compile OK; import/on_batch OK; kit SDK unittest OK (pump 12 / bars 16). grade-local blocked locally: no python3.13/docker on this machine.
