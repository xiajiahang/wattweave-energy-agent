import type {ObservationPage} from '../../api/client';

const groups: Record<string, string> = {
  base_prompt:'基础提示词', knowledge_index:'知识索引', framework_instructions:'框架指令',
  plant_time:'电站时间', tool_definitions:'工具定义', user_messages:'用户消息',
  assistant_history:'历史回答', skill_references:'Skill 与参考资料',
  plant_tool_results:'电站工具结果', conversation_summary:'会话摘要', other:'其他',
};
const purposes: Record<string, string> = {agent:'主 Agent', conversation_summary:'历史压缩', title:'标题'};
const ms = (value: number | null | undefined) => value == null ? '未采集' : `${value.toFixed(0)} ms`;
const count = (value: number | null | undefined) => value == null ? '未报告' : value.toLocaleString();

export function ModelObservations({data, onMore}: {data: ObservationPage | null; onMore?: () => void}) {
  if (!data?.enabled) return null;
  return <details className="mx-4 mb-2 max-h-80 overflow-auto rounded border border-stone-200 p-3 text-xs text-stone-700">
    <summary className="cursor-pointer">模型调用观测</summary>
    {data.unavailable ? <p role="status">观测数据暂时不可用</p> : null}
    {!data.turns.length && !data.unavailable ? <p>暂无采集记录</p> : null}
    {data.turns.map(turn => <details key={turn.turn_id} className="mt-3">
      <summary>本轮 {turn.status} · 正文等待 {ms(turn.turn_first_answer_ms)} · 执行 {ms(turn.turn_duration_ms)}</summary>
      {turn.incomplete ? <p>部分观测未保存</p> : null}
      {Object.entries(turn.by_purpose ?? {}).map(([purpose, aggregate]) => <p key={purpose}>
        {purposes[purpose] ?? purpose}：{aggregate.calls} 次调用 · 累计输入 {aggregate.usage.input_tokens?.observed ?? 0}
        {aggregate.usage.input_tokens?.complete ? '（完整）' : '（部分）'}
      </p>)}
      {turn.calls.map(call => <details key={call.model_call_id} className="mt-2 border-t border-stone-100 pt-2">
        <summary>{purposes[call.call_purpose] ?? call.call_purpose} · {call.model ?? '未知模型'} · {call.status}</summary>
        <p>首输出：{ms(call.model_ttft_ms)} · 类型：{call.first_output_kind ?? '未采集'} · 正文：{ms(call.first_answer_ms)} · 耗时：{ms(call.model_duration_ms)}</p>
        <p>输入 {count(call.usage.input_tokens)} · 缓存 {count(call.usage.cached_input_tokens)} · 输出 {count(call.usage.output_tokens)} · 推理 token {count(call.usage.reasoning_tokens)}</p>
        {call.first_token_time ? <p>首输出时间：{call.first_token_time}</p> : null}
        <p>输入组成：tokenizer 估算，非账单精确拆分 · {call.composition.encoding ?? '不可用'}{call.composition.fallback ? '（fallback）' : ''}</p>
        {call.composition.status === 'available' ? <>
          <table className="my-2 w-full text-left"><thead><tr><th>来源</th><th>估算 token</th><th>占比</th></tr></thead>
            <tbody>{call.composition.groups.map(group => <tr key={group.name}>
              <td>{groups[group.name] ?? group.name}</td><td>{group.estimated_tokens}</td><td>{(group.share * 100).toFixed(1)}%</td>
            </tr>)}</tbody></table>
          <p>估算总量 {count(call.composition.estimated_input_tokens)} · 实际减估算 {count(call.composition.actual_delta_tokens)}</p>
        </> : <p>输入组成不可用</p>}
        <details className="mt-2"><summary>推理摘要 · {call.summary_status}</summary>
          {call.reasoning_summary.length ? call.reasoning_summary.map((text, i) => <p key={i} className="whitespace-pre-wrap">{text}</p>) : <p>未返回摘要</p>}
        </details>
        {call.input_snapshot !== undefined ? <details><summary>输入快照（adapter 输入）</summary>
          <pre className="overflow-auto whitespace-pre-wrap">{JSON.stringify(call.input_snapshot, null, 2)}</pre>
        </details> : null}
      </details>)}
    </details>)}
    {data.next_offset != null && onMore ? <button className="mt-3 underline" onClick={onMore}>加载更早记录</button> : null}
  </details>;
}
