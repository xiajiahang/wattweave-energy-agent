// frontend/src/components/TodoPanel.tsx
import type { Todo } from "../state/agentState";

const ICON: Record<Todo["status"], string> = {
  completed: "✓",
  in_progress: "▶",
  pending: "○",
};

export function TodoPanel({ todos }: { todos: Todo[] }) {
  if (todos.length === 0) return null;
  return (
    <aside data-testid="todo-panel" className="w-56 shrink-0 border-l p-3">
      <h2 className="mb-2 text-xs font-semibold text-gray-500">任务计划</h2>
      <ul className="space-y-1 text-sm">
        {todos.map((todo, index) => (
          <li
            key={todo.content ?? index}
            data-testid={`todo-item-${todo.status}`}
            className={todo.status === "in_progress" ? "font-medium text-blue-700" : "text-gray-700"}
          >
            <span className="mr-1">{ICON[todo.status] ?? ICON.pending}</span>
            {todo.content}
          </li>
        ))}
      </ul>
    </aside>
  );
}
