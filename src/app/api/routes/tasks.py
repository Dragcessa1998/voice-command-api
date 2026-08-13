from fastapi import APIRouter, HTTPException, status

from src.app.schemas.voice import Task, TaskCreate, TaskReplace, TaskUpdate

router = APIRouter(prefix="/tasks", tags=["tasks"])
tasks: list[Task] = []
_next_task_id = 1


@router.get("", response_model=list[Task])
def get_tasks() -> list[Task]:
    return tasks


@router.post("", response_model=Task, status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate) -> Task:
    global _next_task_id

    task = Task(id=_next_task_id, **payload.model_dump())
    tasks.append(task)
    _next_task_id += 1
    return task


@router.put("/{task_id}", response_model=Task)
def replace_task(
    task_id: int,
    payload: TaskReplace,
) -> Task:
    index = find_task_index(task_id)
    replacement = Task(id=task_id, **payload.model_dump())
    tasks[index] = replacement
    return replacement


@router.patch("/{task_id}", response_model=Task)
def update_task(
    task_id: int,
    payload: TaskUpdate,
) -> Task:
    index = find_task_index(task_id)
    current = tasks[index]
    updated = current.model_copy(update=payload.model_dump(exclude_none=True))
    tasks[index] = updated
    return updated


@router.delete("/{task_id}")
def delete_task(task_id: int) -> dict[str, str]:
    index = find_task_index(task_id)
    tasks.pop(index)
    return {"message": f"Task {task_id} deleted successfully"}


def find_task_index(task_id: int) -> int:
    for index, task in enumerate(tasks):
        if task.id == task_id:
            return index
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Task {task_id} not found",
    )


def reset_tasks() -> None:
    """Reset in-memory state. Intended for tests and local demonstrations."""
    global _next_task_id
    tasks.clear()
    _next_task_id = 1
