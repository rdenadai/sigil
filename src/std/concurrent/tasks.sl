module std.concurrent.tasks

# Groups of Tasks: work that ends together with all the Tasks that it starts (SEP-093).

# The result of the work, when the work and all the Tasks started under it have ended. An Err of the work cancels the
# others, and so does a cancel of the group.
export async fn group[T](work: Task[T]) -> T:
    run_group(work)
    return await work
