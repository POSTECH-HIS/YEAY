import type { SearchState } from '../api/client'

interface Props {
  search: SearchState | null
  searching: boolean
}

// Shows only videos returned by the YouTube Data API. "planned" is never shown as a success.
export function SearchResults({ search, searching }: Props) {
  if (!search) return null
  if (search.status === 'planned' || searching) {
    return (
      <section className="search" aria-busy="true">
        <p className="search__state">
          <span className="spinner" role="status" /> ‘{search.query}’ YouTube 검색 중…
        </p>
      </section>
    )
  }
  if (search.status === 'error') {
    return (
      <section className="search">
        <p className="search__state is-error">{search.message ?? 'YouTube 검색에 실패했어요.'}</p>
      </section>
    )
  }
  if (search.status === 'empty') {
    return (
      <section className="search">
        <p className="search__state">‘{search.query}’ 검색 결과가 없어요.</p>
      </section>
    )
  }
  return (
    <section className="search" aria-label="YouTube 검색 결과">
      <p className="search__head">
        YouTube 검색: <b>{search.query}</b>
      </p>
      <ul className="videos">
        {search.videos.slice(0, 3).map((v) => (
          <li key={v.video_id}>
            <a className="video" href={v.url} target="_blank" rel="noopener noreferrer">
              {v.thumbnail_url ? (
                <img className="video__thumb" src={v.thumbnail_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
              ) : (
                <span className="video__thumb video__thumb--empty" aria-hidden />
              )}
              <span className="video__meta">
                <span className="video__title">{v.title}</span>
                <span className="video__channel">{v.channel}</span>
              </span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  )
}
