# Runtime errors

When a program performs an invalid operation that cannot return a `Result` or
`Option`, report the error on standard error and terminate with a nonzero exit
status. Identify the operation and explain the failure. For an invalid index,
include both the index and the collection length. Keep internal invariant traps
separate from user-facing errors. Cover the message, exit status, and normal
behavior with native tests.
