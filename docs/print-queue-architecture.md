# Central Print Queue Architecture (Phase 5)

## 1. Tables

1. **`public.print_orders`** — Metadata only (never PDF binary data): `id`, `order_number`, `owner_user_id`, `document_name`, `document_page_count`, `file_size`, `print_mode` (`black_white` | `colour`), `print_sides` (`single` | `double`), `copies`, `page_range`, `storage_object_path` (reserved for future Supabase Storage), `payment_status`, `order_status`, `failure_reason`, `created_at`, `updated_at`.
2. **`public.print_queue`** — Central FIFO queue: `id`, `order_id` (`UNIQUE` FK), `queue_number` (`UNIQUE` monotonic `BIGINT`), `queue_status`, `printer_device_id` (nullable FK), `claim_token`, `attempt_count`, `failure_reason`, `created_at`, `claimed_at`, `printing_at`, `completed_at`, `failed_at`, `cancelled_at`, `updated_at`.
3. **`public.printer_devices`** — Registered physical printer metadata (defaults to `offline`, `last_seen_at = NULL`): `id`, `printer_name`, `connection_status`, `current_job_id` (`UNIQUE` FK), `last_seen_at`, `created_at`, `updated_at`.

## 2. Applying Migrations

Frontend publishable/anon keys cannot run DDL statements. Apply both migrations in order using the **Supabase Dashboard → SQL Editor** or **Supabase CLI** (`supabase db push`):

1. `supabase/migrations/202612230001_create_print_orders_and_queue.sql`
2. `supabase/migrations/202612230002_queue_functions_and_rls.sql`

Then run `supabase/tests/print_queue_test.sql` (wrapped in `BEGIN ... ROLLBACK`) to verify all queue invariants, constraints, FIFO ordering, failure/cancellation handling, and RLS restrictions.

## 3. Atomic Database Functions

| Function | Allowed Role | Responsibility |
| :--- | :--- | :--- |
| `create_print_order` | `authenticated` | Creates an order owned by `(select auth.uid())`, forcing `awaiting_payment` |
| `admit_paid_order_to_queue` | `service_role` | Row lock, verifies `payment_status = 'paid'`, idempotent, allocates unique FIFO `queue_number` |
| `claim_next_print_job` | `service_role` | Advisory lock + single-active check + `FOR UPDATE SKIP LOCKED`, assigns `claim_token` |
| `transition_print_job_status` | `service_role` | Validates transitions, preserves failed jobs with `failure_reason`, clears `current_job_id` on terminal states |
| `get_student_order_tracking` | `authenticated` | Owner-scoped tracking read with live `jobs_ahead` (`estimated_wait_minutes` remains `NULL`) |

## 4. Security & RLS

- `print_orders`: Students `SELECT` and `INSERT` (strictly `awaiting_payment`) only for `(select auth.uid()) = owner_user_id`. No client `UPDATE`/`DELETE`.
- `print_queue`: Students `SELECT` only rows linked to their own orders. No client `INSERT`/`UPDATE`/`DELETE`.
- `printer_devices`: RLS enabled with zero `anon`/`authenticated` policies; `service_role` only.
- Service-role/secret keys are never referenced in frontend code.

## 5. Remaining Dependencies

- **Authentication:** Required before students can create or track their own orders via RLS (`owner_user_id = auth.uid()`).
- **Supabase Storage:** Required in a later phase to store uploaded PDFs (`storage_object_path`).
- **Payment Verification Backend:** Required before calling `admit_paid_order_to_queue`.
- **Authenticated Print Agent Backend:** Required before calling `claim_next_print_job` / `transition_print_job_status`.
