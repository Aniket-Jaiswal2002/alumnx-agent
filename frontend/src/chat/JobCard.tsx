import type { Job } from '../api'

const strength = (score: number) => (score >= 80 ? 'strong' : score >= 60 ? 'good' : 'partial')

export default function JobCard({ job }: { job: Job }) {
  const listed = [...new Set(job.location.split(' | '))]
  const places = listed.filter((p) => !listed.some((other) => other.endsWith(`, ${p}`))).join(' / ') // "Pune, India" already says India
  const facts = [places, job.mode, job.experience].filter(Boolean)
  return (
    <li className="job">
      <div className="job-top">
        <div>
          <h3>{job.title}</h3>
          {job.company && <p className="company">{job.company}</p>}
        </div>
        {job.score !== null && <span className={`match ${strength(job.score)}`}>{job.partial ? `Partial match · ${job.score}%` : `${job.score}% match`}</span>}
        {job.relevant && <span className="match good">Relevant</span>}
      </div>
      {facts.length > 0 && <p className="facts">{facts.map((f) => <span key={f}>{f}</span>)}</p>}
      {job.why && <p>{job.why}</p>}
      {job.matched_skills.length > 0 && (
        <div className="skills" role="group" aria-label="Your matching skills">{job.matched_skills.map((s) => <span key={s}>{s}</span>)}</div>
      )}
      {job.gap && !/^none\b/i.test(job.gap) && <p className="gap"><b>Gap:</b> {job.gap}</p>}
      <a className="apply" href={job.url} target="_blank" rel="noreferrer" aria-label={`Apply for ${job.title}`}>Apply</a>
    </li>
  )
}
