
"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { DocumentCameraCapture } from "@/components/DocumentCameraCapture";
import { ChallengeAction, LiveSelfieCapture } from "@/components/LiveSelfieCapture";
import {
  clearToken,
  createOrGetSubmission,
  getCurrentUser,
  getSubmission,
  submitKycForProcessing,
  uploadKycDocument,
  uploadSelfieSequence,
} from "@/lib/api";
import { DocumentType, KycStatus, KycSubmission, User } from "@/types/kyc";

const STATUS_LABELS: Record<KycStatus, { label: string; color: string }> = {
  pending: { label: "En attente d'envoi", color: "bg-slate-100 text-slate-700" },
  processing: { label: "Analyse IA en cours...", color: "bg-blue-100 text-blue-700" },
  under_review: { label: "En cours de revue manuelle", color: "bg-amber-100 text-amber-800" },
  approved: { label: "Vérifié et approuvé", color: "bg-emerald-100 text-emerald-800" },
  rejected: { label: "Refusé", color: "bg-red-100 text-red-700" },
};

const DOC_SLOTS: {
  type: DocumentType;
  title: string;
  description: string;
  required: boolean;
}[] = [
  {
    type: "id_front",
    title: "Pièce d'identité (Recto / Page photo)",
    description:
      "CNI, passeport ou permis : filmez la face avant ou la page principale avec photo.",
    required: true,
  },
  {
    type: "id_back",
    title: "Pièce d'identité (Verso)",
    description:
      "Recommandé pour une CNI ou un permis. Pour un passeport, seule la page photo suffit : vous pouvez ignorer ce champ.",
    required: false,
  },
  {
    type: "selfie",
    title: "Selfie de vérification",
    description: "Capture en direct depuis votre caméra (import galerie désactivé).",
    required: true,
  },
];

export default function KycUploadPage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [submission, setSubmission] = useState<KycSubmission | null>(null);
  const [uploadingType, setUploadingType] = useState<DocumentType | null>(null);
  const [capturedDocs, setCapturedDocs] = useState<{
    id_front: File | null;
    id_back: File | null;
  }>({
    id_front: null,
    id_back: null,
  });
  const [submitting, setSubmitting] = useState(false);
  const [, setLastChallenge] = useState<ChallengeAction | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    try {
      const me = await getCurrentUser();
      setUser(me);
      const sub = await createOrGetSubmission();
      setSubmission(sub);
    } catch {
      clearToken();
      router.push("/");
    }
  }, [router]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Rafraîchissement automatique tant que Celery traite le dossier
  useEffect(() => {
    if (!submission || submission.status !== "processing") return;
    const interval = setInterval(async () => {
      try {
        const updated = await getSubmission(submission.id);
        setSubmission(updated);
      } catch {
        // ignorer erreur ponctuelle
      }
    }, 3000);
    return () => clearInterval(interval);
  }, [submission]);

  async function handleCapturedDocument(
    docType: "id_front" | "id_back",
    file: File | null
  ) {
    setCapturedDocs((prev) => ({ ...prev, [docType]: file }));
    if (!file || !submission) return;

    setUploadingType(docType);
    setError(null);
    try {
      await uploadKycDocument(submission.id, docType, file);
      const refreshed = await getSubmission(submission.id);
      setSubmission(refreshed);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Échec de l'envoi du document");
    } finally {
      setUploadingType(null);
    }
  }

  async function handleSelfieSequenceCapture(files: File[], challenge: ChallengeAction) {
    if (!files.length || !submission) return;
    setUploadingType("selfie");
    setLastChallenge(challenge);
    setError(null);
    try {
      await uploadSelfieSequence(submission.id, files);
      const refreshed = await getSubmission(submission.id);
      setSubmission(refreshed);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Échec de l'envoi de la séquence selfie");
    } finally {
      setUploadingType(null);
    }
  }

  async function handleSubmitDossier() {
    if (!submission) return;
    setSubmitting(true);
    setError(null);
    try {
      const updated = await submitKycForProcessing(submission.id);
      setSubmission(updated);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Impossible de soumettre le dossier");
    } finally {
      setSubmitting(false);
    }
  }

  if (!user || !submission) {
    return (
      <div className="min-h-screen flex items-center justify-center text-slate-600">
        Chargement de votre espace KYC...
      </div>
    );
  }

  const uploadedTypes = new Set(submission.documents.map((d) => d.doc_type));
  const canSubmit =
    submission.status === "pending" &&
    uploadedTypes.has("id_front") &&
    uploadedTypes.has("selfie");
  const statusInfo = STATUS_LABELS[submission.status];

  return (
    <main className="min-h-screen bg-slate-50 py-10 px-4">
      <div className="max-w-3xl mx-auto space-y-6">
        <header className="flex items-center justify-between bg-white p-6 rounded-2xl border border-slate-200 shadow-xs">
          <div>
            <h1 className="text-xl font-bold text-slate-900">Mon dossier KYC</h1>
            <p className="text-sm text-slate-500">
              Connecté en tant que {user.full_name || user.email}
            </p>
          </div>
          <div className="flex items-center gap-3">
            {user.role === "admin" && (
              <button
                onClick={() => router.push("/admin")}
                className="text-sm font-medium text-blue-600 hover:underline"
              >
                Dashboard Admin
              </button>
            )}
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

        {/* Statut actuel */}
        <section className="bg-white p-6 rounded-2xl border border-slate-200 shadow-xs space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-medium text-slate-600">
              Statut de la vérification :
            </span>
            <span
              className={`px-3 py-1 rounded-full text-xs font-semibold ${statusInfo.color}`}
            >
              {statusInfo.label}
            </span>
          </div>

          {(submission.document_expiry_date ||
            submission.extracted_data?.parsed_expiration_date ||
            submission.extracted_data?.expiry_date) && (
            <p className="text-sm text-slate-600">
              Date d&apos;expiration détectée :{" "}
              <strong className="text-slate-900">
                {
                  (submission.document_expiry_date ||
                    submission.extracted_data?.parsed_expiration_date ||
                    submission.extracted_data?.expiry_date) as string
                }
              </strong>
            </p>
          )}

          {submission.confidence_score !== null && (
            <p className="text-sm text-slate-600">
              Score de confiance automatique :{" "}
              <strong className="text-slate-900">
                {Math.round(submission.confidence_score * 100)}%
              </strong>
            </p>
          )}

          {submission.review_notes && (
            <div
              className={`rounded-lg border p-3 text-xs whitespace-pre-wrap ${
                submission.status === "rejected"
                  ? "bg-red-50 border-red-200 text-red-800 font-medium"
                  : "bg-slate-50 border-slate-200 text-slate-700"
              }`}
            >
              {submission.review_notes}
            </div>
          )}
        </section>


        {/* Capture instantanée des documents (Recto / Verso) */}
        <section className="grid md:grid-cols-2 gap-4">
          {DOC_SLOTS.filter(
            (slot): slot is {
              type: "id_front" | "id_back";
              title: string;
              description: string;
              required: boolean;
            } => slot.type === "id_front" || slot.type === "id_back"
          ).map((slot) => {
            const doc = submission.documents.find((d) => d.doc_type === slot.type);
            const isUploading = uploadingType === slot.type;

            return (
              <div
                key={slot.type}
                className="bg-white p-5 rounded-2xl border border-slate-200 shadow-xs flex flex-col justify-between space-y-4"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="font-semibold text-slate-900 text-sm">
                      {slot.title}
                    </h2>
                    {slot.required ? (
                      <span className="text-[11px] font-medium text-blue-600 bg-blue-50 px-2 py-0.5 rounded">
                        Requis
                      </span>
                    ) : (
                      <span className="text-[11px] font-medium text-slate-600 bg-slate-100 px-2 py-0.5 rounded">
                        Optionnel
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-500 mt-1.5">
                    {slot.description}
                  </p>

                  {doc ? (
                    <div className="mt-3 rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-xs text-emerald-800">
                      Fichier enregistré ({doc.mime_type.replace("image/", "").toUpperCase()})
                    </div>
                  ) : (
                    <div className="mt-3 rounded-lg bg-slate-50 border border-dashed border-slate-300 px-3 py-2 text-xs text-slate-500">
                      Aucune capture enregistrée
                    </div>
                  )}
                </div>

                {submission.status === "pending" && (
                  <div className="space-y-2">
                    <DocumentCameraCapture
                      slotType={slot.type}
                      label={
                        doc
                          ? "Reprendre la capture en direct"
                          : "Filmer / Capturer maintenant"
                      }
                      capturedFile={capturedDocs[slot.type]}
                      onCapture={(file) => void handleCapturedDocument(slot.type, file)}
                      onClear={() => void handleCapturedDocument(slot.type, null)}
                    />
                    {isUploading && (
                      <p className="text-xs font-medium text-blue-600">
                        Envoi sécurisé en cours...
                      </p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </section>

        {/* Capture selfie en direct (uniquement lorsque le dossier est en attente) */}
        {submission.status === "pending" ? (
          <section className="space-y-2">
            {uploadedTypes.has("selfie") && (
              <div className="rounded-lg bg-blue-50 border border-blue-200 px-4 py-2.5 text-xs font-medium text-blue-800">
                Selfie enregistré sur votre dossier. Vous pouvez reprendre la capture si besoin.
              </div>
            )}
            <LiveSelfieCapture
              disabled={uploadingType === "selfie"}
              onCaptureFrames={handleSelfieSequenceCapture}
            />
          </section>
        ) : (
          <section className="bg-white p-5 rounded-2xl border border-slate-200 shadow-xs">
            <h2 className="font-semibold text-slate-900 text-sm">
              Selfie de vérification
            </h2>
            <p className="text-xs text-slate-500 mt-1">
              {uploadedTypes.has("selfie")
                ? "Selfie capturé en direct et transmis pour analyse."
                : "Aucun selfie enregistré."}
            </p>
          </section>
        )}

        {error && (
          <div className="rounded-lg bg-red-50 border border-red-200 p-4 text-sm text-red-700">
            {error}
          </div>
        )}

        {submission.status === "pending" && (
          <div className="flex justify-end">
            <button
              onClick={handleSubmitDossier}
              disabled={!canSubmit || submitting}
              className="rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-40 text-white font-semibold px-6 py-3 text-sm transition"
            >
              {submitting
                ? "Soumission en cours..."
                : "Soumettre mon dossier pour vérification"}
            </button>
          </div>
        )}
      </div>
    </main>
  );
}
