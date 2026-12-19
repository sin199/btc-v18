const paths = {
  git:'M9 22v-4.1c-4.1 1.1-4.1-2-5.8-2.7M15 22v-3.5c0-1 .1-1.6-.6-2.3 3.4-.4 6.7-1.7 6.7-7.2 0-1.4-.5-2.6-1.4-3.6.2-.6.6-1.9-.1-3.5-1.8 0-3 1-4.2 1.6a17 17 0 0 0-6.8 0C7.4 2.9 6.2 1.9 4.4 1.9c-.7 1.6-.3 2.9-.1 3.5C3.4 6.4 3 7.6 3 9c0 5.5 3.3 6.8 6.7 7.2-.5.6-.7 1.1-.7 1.7',
  refresh:'M20 5v5h-5M4 19v-5h5M4.4 9a8 8 0 0 1 14.9-.5M19.6 15a8 8 0 0 1-14.9.5',
  expand:'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5',
  pulse:'M2 12h5l3-9 4 18 3-9h5', eye:'M2 12Q12-4 22 12 12 28 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  rise:'M2 17l7-7 4 4 8-9M15 5h6v6',fund:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M14.8 9c0-2.8-5.6-2.5-5.6.3s5.6 2 5.6 5c0 2.8-5.6 2.8-5.6-.2M12 5v2m0 10v2',
  stack:'M3 7l9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  down:'m6 9 6 6 6-6', left:'m15 6-6 6 6 6',right:'m9 6 6 6-6 6',check:'m5 12 4 4 10-10',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',list:'M9 5h12M9 12h12M9 19h12M3 5h1m-1 7h1m-1 7h1',
  chart:'M4 19V5m0 14h17M8 15l4-5 3 2 5-7', bolt:'M14 2 4 14h7l-1 8 10-12h-7Z',info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.5',
  close:'m6 6 12 12M6 18 18 6', pause:'M9 5v14m6-14v14'
}
export const icon = (name,n=18)=>`<svg width="${n}" height="${n}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`
export const coin = `<svg width="35" height="35" viewBox="0 0 32 32" aria-hidden="true"><circle fill="#fa9518" cx="16" cy="16" r="16"/><g transform="rotate(14 16 16)" fill="white"><path fill-rule="evenodd" d="M9 8h9q6 0 6 4.1 0 2.9-2.7 3.6 3.5.8 3.5 4 0 4.4-6.9 4.4H9v-2.5h2.3V10.3H9zM15 10.5v4.1h2.6q2.4 0 2.4-2.1 0-2-2.8-2zM15 17v4.5h2.9q3 0 3-2.3 0-2.2-3.6-2.2z"/><path d="M13 5h2v4h-2zm4 0h2v4h-2zm-4 18h2v4h-2zm4 0h2v4h-2z"/></g></svg>`
