import React, { FormEvent, useCallback, useEffect, useState } from 'react';
import { AlertCircle, BrainCircuit, Clock3, FlaskConical, RefreshCw, Sparkles } from 'lucide-react';

interface CandidateScore {
  protein_id: string;
  benefit_score: number;
  toxicity_risk: number;
  uncertainty: number;
  ranking_score: number;
  model_version: string;
}

interface ValidationMetrics {
  status: 'available' | 'limited' | 'unavailable';
  reason: string | null;
  seed: number;
  fraction: number;
  training_protein_count: number;
  validation_protein_count: number;
  training_example_count: number;
  validation_example_count: number;
  metrics: {
    outcome_mae: number;
    outcome_rmse: number;
    toxicity_mae: number;
    toxicity_rmse: number;
  } | null;
}

interface TrainingRun {
  version: string;
  exampleCount: number;
  metrics: {
    training_outcome_mae?: number;
    training_outcome_rmse?: number;
    training_toxicity_mae?: number;
    training_toxicity_rmse?: number;
    validation?: ValidationMetrics;
  };
  createdAt: string | null;
}

interface TrainingExampleForm {
  proteinId: string;
  sequence: string;
  assay: string;
  outcome: string;
  toxicity: string;
  evidenceQuality: string;
  source: string;
}

const initialTrainingExample: TrainingExampleForm = {
  proteinId: '',
  sequence: '',
  assay: '',
  outcome: '',
  toxicity: '0',
  evidenceQuality: '1',
  source: '',
};

async function readError(response: Response): Promise<string> {
  const body = await response.json().catch(() => null);
  if (typeof body?.detail === 'string') return body.detail;
  if (typeof body?.error === 'string') return body.error;
  return `Request failed with HTTP ${response.status}.`;
}

function formatMetric(value: number | undefined): string {
  return typeof value === 'number' ? value.toFixed(4) : '—';
}

interface MLWorkbenchProps {
  trainingEnabled: boolean;
}

export const MLWorkbench: React.FC<MLWorkbenchProps> = ({ trainingEnabled }) => {
  const [candidateText, setCandidateText] = useState('');
  const [rankedCandidates, setRankedCandidates] = useState<CandidateScore[]>([]);
  const [modelVersion, setModelVersion] = useState<string | null>(null);
  const [trainingExample, setTrainingExample] = useState(initialTrainingExample);
  const [runs, setRuns] = useState<TrainingRun[]>([]);
  const [isLoadingRuns, setIsLoadingRuns] = useState(true);
  const [isRanking, setIsRanking] = useState(false);
  const [isSavingExample, setIsSavingExample] = useState(false);
  const [isTraining, setIsTraining] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    setIsLoadingRuns(true);
    try {
      const response = await fetch('/api/v1/training/runs?limit=20');
      if (!response.ok) throw new Error(await readError(response));
      const data: { runs: TrainingRun[] } = await response.json();
      setRuns(data.runs);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Failed to load training history.');
    } finally {
      setIsLoadingRuns(false);
    }
  }, []);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const rankCandidates = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setNotice(null);

    const lines = candidateText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    const invalidLineIndex = lines.findIndex((line) => {
      const separator = line.indexOf(',');
      return separator < 1 || separator === line.length - 1;
    });
    if (invalidLineIndex >= 0) {
      setError(`Line ${invalidLineIndex + 1} must use the format protein_id,SEQUENCE.`);
      return;
    }

    const candidates = lines.map((line) => {
      const separator = line.indexOf(',');
      return {
        protein_id: line.slice(0, separator).trim(),
        sequence: line.slice(separator + 1).replace(/\s/g, '').toUpperCase(),
      };
    });

    if (!candidates.length) {
      setError('Enter at least one candidate sequence.');
      return;
    }
    if (candidates.length > 100) {
      setError('Rank no more than 100 candidates per request.');
      return;
    }
    const malformed = candidates.find(
      (candidate) => !candidate.protein_id || !/^[ACDEFGHIKLMNPQRSTVWY]+$/.test(candidate.sequence)
    );
    if (malformed) {
      setError(`Candidate "${malformed.protein_id || 'unknown'}" must have an ID and a sequence using standard amino-acid letters.`);
      return;
    }

    setIsRanking(true);
    try {
      const response = await fetch('/api/v1/candidates/rank', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ candidates }),
      });
      if (!response.ok) throw new Error(await readError(response));
      const data: { model_version: string; candidates: CandidateScore[] } = await response.json();
      setRankedCandidates(data.candidates);
      setModelVersion(data.model_version);
    } catch (requestError) {
      setRankedCandidates([]);
      setError(requestError instanceof Error ? requestError.message : 'Candidate ranking failed.');
    } finally {
      setIsRanking(false);
    }
  };

  const saveTrainingExample = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setIsSavingExample(true);
    try {
      const response = await fetch('/api/v1/training/examples', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          examples: [{
            protein_id: trainingExample.proteinId.trim(),
            sequence: trainingExample.sequence.replace(/\s/g, '').toUpperCase(),
            assay: trainingExample.assay.trim(),
            outcome: Number(trainingExample.outcome),
            toxicity: Number(trainingExample.toxicity),
            evidence_quality: Number(trainingExample.evidenceQuality),
            source: trainingExample.source.trim(),
          }],
        }),
      });
      if (!response.ok) throw new Error(await readError(response));
      setTrainingExample(initialTrainingExample);
      setNotice('Reviewed example saved. Run training explicitly when you are ready.');
      await loadRuns();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Could not save the training example.');
    } finally {
      setIsSavingExample(false);
    }
  };

  const trainModel = async () => {
    setError(null);
    setNotice(null);
    setIsTraining(true);
    try {
      const response = await fetch('/api/v1/training/run', { method: 'POST' });
      if (!response.ok) throw new Error(await readError(response));
      const data: { version: string; example_count: number; metrics: TrainingRun['metrics'] } =
        await response.json();
      setNotice(`Training complete: ${data.version} using ${data.example_count} examples.`);
      await loadRuns();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Model training failed.');
    } finally {
      setIsTraining(false);
    }
  };

  return (
    <section id="ml-workbench" className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-cyan-300">
            <BrainCircuit className="h-5 w-5" />
            <h2 className="text-xl font-bold text-slate-100">Sequence ML workbench</h2>
          </div>
          <p className="mt-1 text-sm text-slate-400">
            Rank supplied sequences and inspect reproducible training evaluations.
          </p>
        </div>
        <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-200">
          Exploratory baseline · not biologically validated
        </span>
      </div>

      <div className="rounded-2xl border border-amber-500/30 bg-amber-950/20 p-4 text-sm text-amber-100">
        <div className="flex items-start gap-2">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <p>
            Research data and training controls are intended for trusted local use only. These endpoints
            have no user authentication; do not expose this service publicly.
          </p>
        </div>
      </div>

      {(error || notice) && (
        <div
          role={error ? 'alert' : 'status'}
          className={`rounded-xl border p-3 text-sm ${
            error
              ? 'border-rose-500/30 bg-rose-950/30 text-rose-200'
              : 'border-emerald-500/30 bg-emerald-950/30 text-emerald-200'
          }`}
        >
          {error || notice}
        </div>
      )}

      <div className="grid gap-5 xl:grid-cols-2">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="mb-4 flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-cyan-300" />
            <h3 className="font-semibold text-slate-100">Rank candidate sequences</h3>
          </div>
          <form onSubmit={rankCandidates} className="space-y-3">
            <label htmlFor="candidate-sequences" className="block text-xs text-slate-400">
              One candidate per line: <code>protein_id,SEQUENCE</code>
            </label>
            <textarea
              id="candidate-sequences"
              value={candidateText}
              onChange={(event) => setCandidateText(event.target.value)}
              placeholder={'candidate-a,ACDEFGHIKLMNPQRSTVWY\ncandidate-b,MKWVTFISLLFLFSSAYS'}
              rows={5}
              className="w-full rounded-xl border border-slate-700 bg-slate-950/80 p-3 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={isRanking}
              className="rounded-lg bg-cyan-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isRanking ? 'Ranking…' : 'Rank candidates'}
            </button>
          </form>

          {rankedCandidates.length > 0 && (
            <div className="mt-5 space-y-3">
              <p className="break-all text-xs text-slate-400">Model version: {modelVersion}</p>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-left text-xs">
                  <thead className="text-slate-400">
                    <tr>
                      <th className="pb-2 pr-3">Protein</th>
                      <th className="pb-2 pr-3">Rank</th>
                      <th className="pb-2 pr-3">Benefit</th>
                      <th className="pb-2 pr-3">Toxicity</th>
                      <th className="pb-2">Uncertainty</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rankedCandidates.map((candidate) => (
                      <tr key={`${candidate.protein_id}-${candidate.model_version}`} className="border-t border-slate-800 text-slate-200">
                        <td className="py-2 pr-3 font-mono">{candidate.protein_id}</td>
                        <td className="py-2 pr-3 font-mono text-cyan-200">{candidate.ranking_score.toFixed(4)}</td>
                        <td className="py-2 pr-3 font-mono">{candidate.benefit_score.toFixed(4)}</td>
                        <td className="py-2 pr-3 font-mono">{candidate.toxicity_risk.toFixed(4)}</td>
                        <td className="py-2 font-mono">{candidate.uncertainty.toFixed(4)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="mb-4 flex items-center gap-2">
            <FlaskConical className="h-4 w-4 text-purple-300" />
            <h3 className="font-semibold text-slate-100">Add reviewed training example</h3>
          </div>
          <p className="mb-4 text-xs text-slate-400">
            The app stores this example directly; it does not provide a reviewer-approval workflow.
            Submit only evidence you have independently reviewed.
          </p>
          {!trainingEnabled && (
            <p className="mb-4 rounded-lg border border-slate-700 bg-slate-950/60 p-3 text-xs text-slate-400">
              Training is disabled by the backend. Set <code>ENABLE_RESEARCH_TRAINING=true</code> only in a trusted local or research environment.
            </p>
          )}
          <form onSubmit={saveTrainingExample} className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-xs text-slate-400">
              Protein ID
              <input required maxLength={32} value={trainingExample.proteinId} onChange={(event) => setTrainingExample({ ...trainingExample, proteinId: event.target.value })} className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
            </label>
            <label className="space-y-1 text-xs text-slate-400">
              Assay
              <input required maxLength={128} value={trainingExample.assay} onChange={(event) => setTrainingExample({ ...trainingExample, assay: event.target.value })} className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
            </label>
            <label className="space-y-1 text-xs text-slate-400 sm:col-span-2">
              Amino-acid sequence
              <textarea required value={trainingExample.sequence} onChange={(event) => setTrainingExample({ ...trainingExample, sequence: event.target.value })} rows={2} className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 font-mono text-xs text-slate-100" />
            </label>
            <label className="space-y-1 text-xs text-slate-400">
              Outcome (0–1)
              <input required type="number" min="0" max="1" step="any" value={trainingExample.outcome} onChange={(event) => setTrainingExample({ ...trainingExample, outcome: event.target.value })} className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
            </label>
            <label className="space-y-1 text-xs text-slate-400">
              Toxicity (0–1)
              <input required type="number" min="0" max="1" step="any" value={trainingExample.toxicity} onChange={(event) => setTrainingExample({ ...trainingExample, toxicity: event.target.value })} className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
            </label>
            <label className="space-y-1 text-xs text-slate-400">
              Evidence quality (0–1)
              <input required type="number" min="0" max="1" step="any" value={trainingExample.evidenceQuality} onChange={(event) => setTrainingExample({ ...trainingExample, evidenceQuality: event.target.value })} className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
            </label>
            <label className="space-y-1 text-xs text-slate-400">
              Source
              <input required maxLength={255} value={trainingExample.source} onChange={(event) => setTrainingExample({ ...trainingExample, source: event.target.value })} className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 text-sm text-slate-100" />
            </label>
            <button
              type="submit"
              disabled={!trainingEnabled || isSavingExample}
              className="rounded-lg border border-purple-500/40 bg-purple-500/10 px-4 py-2 text-sm font-semibold text-purple-100 transition hover:bg-purple-500/20 disabled:cursor-not-allowed disabled:opacity-50 sm:col-span-2"
            >
              {isSavingExample ? 'Saving…' : 'Save reviewed example'}
            </button>
          </form>
          <button
            type="button"
            onClick={trainModel}
            disabled={!trainingEnabled || isTraining}
            className="mt-3 flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-purple-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <BrainCircuit className="h-4 w-4" />
            {isTraining ? 'Training…' : 'Train model explicitly'}
          </button>
        </div>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Clock3 className="h-4 w-4 text-cyan-300" />
            <h3 className="font-semibold text-slate-100">Training history</h3>
          </div>
          <button type="button" onClick={() => void loadRuns()} disabled={isLoadingRuns} className="flex items-center gap-1.5 text-xs text-slate-400 transition hover:text-cyan-200 disabled:opacity-50">
            <RefreshCw className={`h-3.5 w-3.5 ${isLoadingRuns ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
        {isLoadingRuns ? (
          <p className="text-sm text-slate-400">Loading training runs…</p>
        ) : runs.length === 0 ? (
          <p className="text-sm text-slate-400">No model runs yet. Add reviewed examples and train a model in the local research environment.</p>
        ) : (
          <div className="space-y-3">
            {runs.map((run) => {
              const validation = run.metrics?.validation;
              return (
                <article key={run.version} className="rounded-xl border border-slate-800 bg-slate-950/50 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h4 className="break-all font-mono text-sm text-slate-100">{run.version}</h4>
                      <p className="mt-1 text-xs text-slate-400">
                        {run.exampleCount} examples
                        {run.createdAt ? ` · ${new Date(run.createdAt).toLocaleString()}` : ''}
                      </p>
                    </div>
                    <span className={`rounded-full px-2.5 py-1 text-xs ${
                      validation?.status === 'available'
                        ? 'bg-emerald-500/10 text-emerald-300'
                        : validation?.status === 'limited'
                        ? 'bg-amber-500/10 text-amber-300'
                        : 'bg-slate-700/60 text-slate-300'
                    }`}>
                      Validation: {validation?.status || 'not recorded'}
                    </span>
                  </div>
                  {validation?.metrics ? (
                    <>
                      <p className="mt-3 text-xs text-slate-400">
                        Protein-group holdout · seed {validation.seed} · {validation.training_protein_count} train / {validation.validation_protein_count} validation proteins · {validation.validation_example_count} validation examples
                      </p>
                      <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                        {[
                          ['Outcome MAE', validation.metrics.outcome_mae],
                          ['Outcome RMSE', validation.metrics.outcome_rmse],
                          ['Toxicity MAE', validation.metrics.toxicity_mae],
                          ['Toxicity RMSE', validation.metrics.toxicity_rmse],
                        ].map(([label, value]) => (
                          <div key={String(label)} className="rounded-lg bg-slate-900 p-2">
                            <span className="block text-slate-500">{label}</span>
                            <span className="mt-1 block font-mono text-slate-200">{formatMetric(Number(value))}</span>
                          </div>
                        ))}
                      </div>
                    </>
                  ) : (
                    <p className="mt-3 text-xs text-slate-400">
                      {validation?.reason || 'No holdout metrics were recorded for this run.'}
                    </p>
                  )}
                  {validation?.status === 'limited' && validation.reason && (
                    <p className="mt-2 text-xs text-amber-200">{validation.reason}</p>
                  )}
                </article>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
};
