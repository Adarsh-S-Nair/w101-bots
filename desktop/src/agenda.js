// Times are local estimates in Unix seconds. This list never queues a run.
export function agenda(energy, garden, reset, hatch, now = Date.now() / 1000) {
  const events = []
  const pet = energy.pet
  const next = pet?.milestones?.[pet.nextStage]
  if (garden?.deadline || garden?.tone === 'warning') {
    const paid = energy.gardenAction && !energy.youngCheck
    const title = energy.youngCheck
      ? 'Young check'
      : energy.gardenAction === 'replant'
        ? 'Elder check'
        : 'Garden check'
    const budget =
      paid && energy.reserve
        ? energy.enabled && !energy.warning && energy.cap && energy.garden != null
          ? `${energy.garden} energy expected · ${energy.reserve} needed`
          : `${energy.reserve} energy needed`
        : garden.status
    events.push({ bot: 'Gardening', at: garden.deadline || 0, title, hint: budget })
  }
  if (next && energy.enabled && !energy.warning) {
    if (pet.runsNow === 0 && next.first > now && next.first < next.at)
      events.push({
        bot: 'Pets',
        at: next.first,
        title: 'Train ' + pet.name,
        hint: 'Energy for the next run',
      })
    if (next.at > now)
      events.push({
        bot: 'Pets',
        at: next.at,
        title: pet.name + ' → ' + next.stage,
        hint:
          'Est. ' + next.runs + (next.runs === 1 ? ' run' : ' runs') + ' · ' + next.energy + ' energy',
      })
  }
  if (hatch?.ready > now)
    events.push({
      bot: 'Pets',
      at: hatch.ready,
      title: 'Hatching cooldown ends',
      hint: 'Live check before hatching',
    })
  if (reset > now) events.push({ bot: 'Trivia', at: reset, title: 'Trivia reset', hint: 'Estimated' })
  return events.sort((a, b) => a.at - b.at)
}

export function agendaTime(at, now = new Date()) {
  const time = new Date(at * 1000)
  if (time <= now) return 'Now'
  const tomorrow = new Date(now)
  tomorrow.setDate(now.getDate() + 1)
  const day =
    time.toDateString() === now.toDateString()
      ? 'Today'
      : time.toDateString() === tomorrow.toDateString()
        ? 'Tomorrow'
        : time.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
  return day + ' ' + time.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
}
