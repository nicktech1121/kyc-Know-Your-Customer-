"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  adminDecideSubmission,
  adminFetchDocumentBlobUrl,
  adminListSubmissions,
  clearToken,
  getCurrentUser,
} from "@/lib/api";
import { KycStatus, KycSubmission, User } from "@/types/kyc";

export default function AdminDashboardPage() {
  const router = useRouter();
  const [admin, setAdmin] = useState<User | null>(null);
  const [submissions, setSubmissions] = useState<KycSubmission[]>([]);
  const [statusFilter, setStatusFilter] = useState<KycStatus | "">("under_review");
  const [selected, setSelected] = useState<KycSubmission | null>(null);
  const [previews, setPreviews] = useState<Record<string, string>>({});
  const [notes, setNotes] = useState("");
  const [purgeDocs, setPurgeDocs] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetchSubmissions = useCallback(async () => {
    try {
      const list = await adminListSubmissions(statusFilter);
      setSubmissions(list);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Erreur de chargement");
    }
  }, [statusFilter]);

  useEffect(() => {
    (async () => {
      try {
        const me = await getCurrentUser();
        if (me.role !== "admin") {
          router.push("/kyc");
          return;
        }
        setAdmin(me);
      } catch {
        clearToken();
        router.push("/");
      }
    })();
  }, [router]);

  useEffect(() => {
    if (admin) {
      fetchSubmissions();
    }
  }, [admin, fetchSubmissions]);

  async function openSubmission(sub: KycSubmission) {
    setSelected(sub);
    setNotes(sub.review_notes || "");
    setPurgeDocs(false);
    setPreviews({});

    const loaded: Record<string, string> = {};
    for (const doc of sub.documents) {
      try {
        loaded[doc.id] = await adminFetchDocumentBlobUrl(doc.id);
      } catch {
        // fichier déjà purgé ou indisponible
      }
    }
    setPreviews(loaded);
  }

  async function handleDecision(decision: "approved" | "rejected") {
    if (!selected) return;
    setSubmitting(true);
    setError(null);
    try {
      await adminDecideSubmission(selected.id, decision, notes, purgeDocs);
      setSelected(null);
      await fetchSubmissions();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Erreur lors de la décision");
    } finally {
      setSubmitting(false);
    }
  }

  if (!admin) {
    return (
      <div className="min-h-screen flex items-center justify-center text-slate-600">
        Vérification des droits administrateur...
      </div>
    );
  }

  return (
    <main className="min-h-screen bg-slate-50 py-8 px-4">
      <div className="max-w-6xl mx-auto space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4 bg-white p-6 rounded-2xl border border-slate-200 shadow-xs">
          <div>
            <h1 className="text-xl font-bold text-slate-900">
              Dashboard Admin — Revue KYC
            </h1>
            <p className="text-sm text-slate-500">Connecté : {admin.email}</p>
          </div>

          <div className="flex items-center gap-4">
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as KycStatus | "")}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 bg-white"
            >
              <option value="">Tous les statuts</option>
              <option value="under_review">À vérifier (under_review)</option>
              <option value="processing">En traitement (processing)</option>
              <option value="pending">En attente (pending)</option>
              <option value="approved">Approuvés (approved)</option>
              <option value="rejected">Refusés (rejected)</option>
            </select>

            <button
              onClick={() => router.push("/kyc")}
              className="text-sm text-blue-600 hover:underline"
            >
              Vue Utilisateur
            </button>
            <button
              onClick={() => {
                clearToken();
                router.push("/");
              }}
              className="text-sm text-slate-600 hover:text-slate-900"
            >
              Déconnexion
            </button>
          </div>
        </header>

        {error && (
          <div className="rounded-lg bg-red-50 border border-red-200 p-4 text-sm text-red-700">
            {error}
          </div>
        )}

        <div className="grid lg:grid-cols-3 gap-6">
          {/* Liste des dossiers */}
          <section className="lg:col-span-1 bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
            <div className="p-4 border-b border-slate-200 font-semibold text-sm text-slate-800">
              Dossiers ({submissions.length})
            </div>
            <div className="divide-y divide-slate-100 max-h-[650px] overflow-y-auto">
              {submissions.length === 0 ? (
                <p className="p-6 text-sm text-slate-500">
                  Aucun dossier pour ce filtre.
                </p>
              ) : (
                submissions.map((sub) => (
                  <button
                    key={sub.id}
                    onClick={() => openSubmission(sub)}
                    className={`w-full text-left p-4 hover:bg-slate-50 transition ${
                      selected?.id === sub.id ? "bg-blue-50/70" : ""
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xs text-slate-600">
                        {sub.id.slice(0, 8)}...
                      </span>
                      <span className="text-xs font-semibold px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                        {sub.status}
                      </span>
                    </div>
                    <p className="text-xs text-slate-500 mt-1">
                      Score IA :{" "}
                      {sub.confidence_score !== null
                        ? `${Math.round(sub.confidence_score * 100)}%`
                        : "N/A"}{" "}
                      • {sub.documents.length} doc(s)
                    </p>
                  </button>
                ))
              )}
            </div>
          </section>

          {/* Panneau de inspection & décision */}
          <section className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 shadow-xs p-6">
            {!selected ? (
              <div className="h-full flex items-center justify-center text-sm text-slate-500 py-20">
                Sélectionnez un dossier à gauche pour inspecter les pièces et statuer.
              </div>
            ) : (
              <div className="space-y-6">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-4">
                  <div>
                    <h2 className="font-bold text-slate-900">
                      Dossier {selected.id}
                    </h2>
                    <p className="text-xs text-slate-500">
                      Score automatique :{" "}
                      {selected.confidence_score !== null
                        ? `${Math.round(selected.confidence_score * 100)}%`
                        : "Non calculé"}
                    </p>
                  </div>
                  <span className="px-3 py-1 rounded-full text-xs font-semibold bg-slate-100 text-slate-800">
                    {selected.status}
                  </span>
                </div>

                {/* Aperçu des images déchiffrées */}
                <div className="grid sm:grid-cols-3 gap-4">
                  {selected.documents.map((doc) => (
                    <div
                      key={doc.id}
                      className="border border-slate-200 rounded-xl p-3 bg-slate-50"
                    >
                      <p className="text-xs font-semibold text-slate-700 mb-2 uppercase">
                        {doc.doc_type}
                      </p>
                      {previews[doc.id] ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={previews[doc.id]}
                          alt={doc.doc_type}
                          className="w-full h-40 object-contain bg-white rounded border border-slate-200"
                        />
                      ) : (
                        <div className="w-full h-40 flex items-center justify-center text-xs text-slate-400 bg-white rounded border border-slate-200">
                          Aperçu indisponible
                        </div>
                      )}
                    </div>
                  ))}
                </div>
                {selected.extracted_data && (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold uppercase text-slate-700">
                        Données extraites ({selected.extracted_data.source})
                      </span>
                      <span className="text-xs font-medium text-slate-600">
                        Vivacité selfie :{" "}
                        <strong>
                          {selected.liveness_score !== null
                            ? `${Math.round(selected.liveness_score * 100)}%`
                            : "N/A"}
                        </strong>
                      </span>
                    </div>
                    <dl className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
                      <div>
                        <dt className="text-slate-500">Nom</dt>
                        <dd className="font-semibold text-slate-900">
                          {selected.extracted_data.last_name || "—"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Prénom(s)</dt>
                        <dd className="font-semibold text-slate-900">
                          {selected.extracted_data.first_name || "—"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">N° Document</dt>
                        <dd className="font-mono font-semibold text-slate-900">
                          {selected.extracted_data.document_number || "—"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Date de naissance</dt>
                        <dd className="font-semibold text-slate-900">
                          {selected.extracted_data.birth_date || "—"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Expiration</dt>
                        <dd className="font-semibold text-slate-900">
                          {selected.extracted_data.expiry_date || "—"}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-slate-500">Pays / Nat.</dt>
                        <dd className="font-semibold text-slate-900">
                          {selected.extracted_data.issuing_country || "—"} /{" "}
                          {selected.extracted_data.nationality || "—"}
                        </dd>
                      </div>
                    </dl>
                  </div>
                )}
                {/* Notes d'audit / OCR */}
                <div>
                  <label className="block text-sm font-medium text-slate-700 mb-1">
                    Notes de revue & résultats OCR
                  </label>
                  <textarea
                    rows={4}
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 p-3 text-xs text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-600"
                  />
                </div>

                <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={purgeDocs}
                    onChange={(e) => setPurgeDocs(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Purger définitivement les pièces d&apos;identité après décision (RGPD)
                </label>

                <div className="flex items-center justify-end gap-3 pt-2">
                  <button
                    onClick={() => handleDecision("rejected")}
                    disabled={submitting}
                    className="rounded-lg bg-red-600 hover:bg-red-700 disabled:opacity-50 text-white text-sm font-semibold px-5 py-2.5 transition"
                  >
                    Rejeter le dossier
                  </button>
                  <button
                    onClick={() => handleDecision("approved")}
                    disabled={submitting}
                    className="rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-sm font-semibold px-5 py-2.5 transition"
                  >
                    Approuver le dossier
                  </button>
                </div>
              </div>
            )}
          </section>
        </div>
      </div>
    </main>
  );
}
