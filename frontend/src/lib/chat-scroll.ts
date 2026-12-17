type Position = Pick<HTMLElement, "scrollTop" | "scrollHeight" | "clientHeight">

export function scrollPosition({ scrollTop, scrollHeight, clientHeight }: Position): Position {
  return { scrollTop, scrollHeight, clientHeight }
}

// Expanding a tool or resizing the composer changes the distance to the bottom
// without the reader navigating away. Only upward movement should break follow.
export function followsLatest(following: boolean, previous: Position | null, current: Position) {
  if (current.scrollHeight - current.clientHeight - current.scrollTop <= 4) return true
  if (!previous || previous.scrollHeight !== current.scrollHeight || previous.clientHeight !== current.clientHeight) {
    return following
  }
  return following && current.scrollTop >= previous.scrollTop - 1
}
