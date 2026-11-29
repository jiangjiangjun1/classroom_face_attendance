const metricsRoot = document.querySelector("#dashboard-metrics");
const recentTasksRoot = document.querySelector("#recent-tasks");

function tasksForFilter(filter) {
  return [...recentTasksRoot.querySelectorAll("[data-task-state]")].filter(
    (task) => filter === "all" || task.dataset.taskState === filter,
  );
}

function applyFilter(filter) {
  const allTasks = recentTasksRoot.querySelectorAll("[data-task-state]");
  allTasks.forEach((task) => {
    task.hidden = filter !== "all" && task.dataset.taskState !== filter;
  });

  recentTasksRoot.querySelectorAll("[data-filter]").forEach((button) => {
    button.setAttribute(
      "aria-pressed",
      String(button.dataset.filter === filter),
    );
  });

  const empty = recentTasksRoot.querySelector(
    "#recent-tasks-filter-empty",
  );
  if (empty) {
    empty.hidden = allTasks.length === 0 || tasksForFilter(filter).length > 0;
  }
}

function syncRecentLinks() {
  recentTasksRoot
    ?.querySelectorAll("a[data-task-state][href]")
    .forEach((link) => {
      const target = new URL(link.getAttribute("href"), window.location.origin);
      target.searchParams.set("from", "dashboard");
      link.setAttribute("href", `${target.pathname}${target.search}`);
    });
}

metricsRoot?.addEventListener("click", (event) => {
  const card = event.target.closest("[data-metric]");
  if (!card) {
    return;
  }
  recentTasksRoot?.scrollIntoView({ behavior: "smooth", block: "start" });
});

recentTasksRoot?.querySelectorAll("[data-filter]").forEach((button) => {
  button.addEventListener("click", () => applyFilter(button.dataset.filter));
});

applyFilter("all");
syncRecentLinks();
