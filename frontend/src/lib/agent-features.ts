import type { AgentTool } from "../api/agent-workspace"

const order = ["knowledge", "web", "attachments", "documents", "code", "meetings", "notes", "tasks", "other"]

export function agentFeatures(tools: readonly AgentTool[]) {
  return order.map(id => ({
    id,
    tools: tools.filter(tool => (tool.feature_id || "other") === id),
  })).filter(feature => feature.tools.length > 0)
}

export function availableFeatureTools(feature: ReturnType<typeof agentFeatures>[number]) {
  const available = feature.tools.filter(tool => tool.enabled && tool.available)
  if (feature.id === "code" && !available.some(tool => tool.id === "run_python_analysis")) return []
  return available
}
