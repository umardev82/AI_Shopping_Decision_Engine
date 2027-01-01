import { useEffect } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useApp } from '../state'

export function Layout() {
  const { options, optionsError, session, compare, clearCompare } = useApp()
  const { pathname } = useLocation()
  useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  const n = compare?.ids.length ?? 0
  return <>
    <a className="skip" href="#main">Skip to content</a>
    {options?.data_mode === 'demo' && <div className="proto">Demo mode: the retailers and products are fictional samples. No real shops are searched.</div>}
    {optionsError && <div className="proto" role="alert">We could not reach the server. Start the backend, then reload this page.</div>}
    <header className="top"><div className="wrap in">
      <Link className="brand" to="/"><img src="/favicon.svg" width="34" height="34" alt="" /><span>Decision Engine<small>Fashion shopping, with sources</small></span></Link>
      <nav aria-label="Main">
        <NavLink to="/" end>Search</NavLink>
        {session && <NavLink to={`/search/${session}`}>Results</NavLink>}
        <NavLink to="/compare">Compare {n > 0 && <span className="cnt">{n}</span>}</NavLink>
        <NavLink to="/profile">Profile</NavLink>
        <NavLink to="/how">How it works</NavLink>
      </nav>
    </div></header>
    <main id="main"><Outlet /></main>
    <div className="wrap"><footer>Prices and stock are as shown on retailer sites or their Google listings at the time we checked. You buy on the retailer's own site. <Link to="/insights">Team dashboard</Link></footer></div>
    {n > 0 && pathname !== '/compare' && <div className="cbar" role="region" aria-label="Compare selection"><span>{n} selected</span><Link className="btn" to="/compare">Compare</Link><button className="btn link" type="button" onClick={clearCompare}>Clear</button></div>}
  </>
}
