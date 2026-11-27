let userActivityRangeDraft = ['', ''];
let userActivityCalendarMonth = new Date();
function updateUserActivityRangeText() {
  const start = $('userActivityStart').value, end = $('userActivityEnd').value;
  $('userActivityRangeText').textContent = start && end ? `${start}至${end}` : '不限时间';
  $('userActivityRange').open = false;
}
function userActivityDateKey(date) {
  return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
}
function renderUserActivityCalendar() {
  const year = userActivityCalendarMonth.getFullYear(), month = userActivityCalendarMonth.getMonth();
  $('userActivityMonth').textContent = `${year}年${month+1}月`;
  const [start, end] = userActivityRangeDraft;
  $('userActivityRangeHint').textContent = start ? (end ? `${start}至${end}` : `${start}起，请选择结束日期`) : '请选择开始日期和结束日期';
  const offset = (new Date(year,month,1).getDay()+6)%7;
  const count = new Date(year,month+1,0).getDate();
  const today = userActivityDateKey(new Date());
  let days = '<span></span>'.repeat(offset);
  for (let day=1;day<=count;day++) {
    const key = userActivityDateKey(new Date(year,month,day));
    const edge = key===start || key===end, inside = start && end && key>start && key<end, isToday = key===today;
    days += `<button type="button" data-activity-date="${key}" aria-label="${key}${isToday?'（今天）':''}" aria-pressed="${edge}"${isToday?' aria-current="date" title="今天"':''} class="${edge?'range-edge':inside?'range-inside':''}${isToday?' is-today':''}">${day}</button>`;
  }
  $('userActivityCalendarDays').innerHTML = days;
}
$('userActivityRange').ontoggle = () => {
  if (!$('userActivityRange').open) return;
  userActivityRangeDraft = [$('userActivityStart').value, $('userActivityEnd').value];
  const start = userActivityRangeDraft[0];
  userActivityCalendarMonth = start ? new Date(`${start}T00:00:00`) : new Date();
  renderUserActivityCalendar();
};
$('userActivityCalendarDays').onclick = event => {
  const day = event.target.closest('[data-activity-date]')?.dataset.activityDate;
  if (!day) return;
  const start = userActivityRangeDraft[0];
  userActivityRangeDraft = !start || userActivityRangeDraft[1] ? [day,''] : [start,day].sort();
  renderUserActivityCalendar();
};
$('userActivityMonthPrev').onclick = () => { userActivityCalendarMonth.setMonth(userActivityCalendarMonth.getMonth()-1,1); renderUserActivityCalendar(); };
$('userActivityMonthNext').onclick = () => { userActivityCalendarMonth.setMonth(userActivityCalendarMonth.getMonth()+1,1); renderUserActivityCalendar(); };
$('userActivityRangeCancel').onclick = () => { $('userActivityRange').open = false; $('userActivityRangeTrigger').focus(); };
$('userActivityRange').onkeydown = event => { if(event.key==='Escape') { event.preventDefault(); $('userActivityRangeCancel').onclick(); } };
$('userActivityRangeClear').onclick = () => { userActivityRangeDraft = ['', '']; renderUserActivityCalendar(); };
$('userActivityRangeApply').onclick = () => {
  if (userActivityRangeDraft[0] && !userActivityRangeDraft[1]) { $('userActivityRangeHint').textContent = '请选择结束日期'; return; }
  [$('userActivityStart').value, $('userActivityEnd').value] = userActivityRangeDraft;
  updateUserActivityRangeText();
  $('userActivityFilters').requestSubmit();
  $('userActivityRangeTrigger').focus();
};
