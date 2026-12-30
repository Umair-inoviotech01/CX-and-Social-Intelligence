export function flattenTree(nodes, depth = 0) {
  const rows = []
  for (const node of nodes || []) {
    rows.push({ ...node, depth })
    rows.push(...flattenTree(node.children || [], depth + 1))
  }
  return rows
}

export function locationOptionLabel(location) {
  const indent = location.depth ? `${'— '.repeat(location.depth)}` : ''
  return `${indent}${location.title} (${location.level})`
}
