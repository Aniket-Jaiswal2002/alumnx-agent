import type { Job } from '../api'

const fit = (score: number) => (score >= 80 ? 'Strong match' : score >= 60 ? 'Good match' : 'Partial match')

export default function JobCard({ job }: { job: Job }) {
  const places = [...new Set(job.location.split(' | '))].join(' / ')
  const facts = [job.company, places, job.mode, job.experience].filter(Boolean)
  return (
    <li className="job">
      <h3><a href={job.url} target="_blank" rel="noreferrer">{job.title}</a></h3>
      <p className="facts">{facts.join(' · ')}</p>
      {job.why && <p><b>Why this matches:</b> {job.why}</p>}
      {job.matched_skills.length > 0 && <p><b>Your skills:</b> {job.matched_skills.join(', ')}</p>}
      {job.gap && <p><b>Gap:</b> {job.gap}</p>}
      {job.score !== null && <p className="fit">{fit(job.score)}</p>}
    </li>
  )
}
