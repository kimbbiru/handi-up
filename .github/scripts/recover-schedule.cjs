'use strict'

// The longest interval between refresh triggers is 30 minutes. Allow 15 more for delivery.
const graceMinutes = 45

module.exports = async function recoverSchedule({actions, repo, branch, due, dryRun, now = Date.now()}) {
  if (!due) return '현재 보충할 수집이 없습니다.'

  const workflow = {...repo, workflow_id: 'refresh.yml'}
  const {data: configuration} = await actions.getWorkflow(workflow)
  if (configuration.state !== 'active') return '수집 워크플로가 비활성 상태입니다.'

  async function latest(filters) {
    const {data} = await actions.listWorkflowRuns({...workflow, branch, per_page: 1, ...filters})
    return data.workflow_runs[0]
  }

  const since = new Date(now - graceMinutes * 60_000).toISOString()
  for (const event of ['schedule', 'workflow_dispatch']) {
    const run = await latest({event, created: '>=' + since})
    if (run) return `최근 ${graceMinutes}분 내 ${event} 실행 #${run.id}이 있습니다.`
  }
  // Other work shares the lock. Queue one recovery behind it; the plan checks main again
  // once it owns the lock. An outstanding recovery still covers a gap older than 45 minutes.
  for (const status of ['in_progress', 'pending', 'queued', 'waiting', 'requested']) {
    for (let page = 1; ; page++) {
      const {data} = await actions.listWorkflowRuns({...workflow, branch, event: 'workflow_dispatch', status, per_page: 100, page})
      const outstanding = data.workflow_runs.find(run => run.display_title === 'Scheduled collection recovery')
      if (outstanding) return `보충 실행 #${outstanding.id}이 ${status} 상태입니다.`
      if (data.workflow_runs.length < 100) break
    }
  }

  if (dryRun) return '보충 실행 조건을 충족했습니다. 수동 진단으로 확인했습니다.'
  await actions.createWorkflowDispatch({...workflow, ref: branch, inputs: {recover_schedule: true}})
  return '예약 실행 공백을 확인해 수집 보충을 요청했습니다.'
}
