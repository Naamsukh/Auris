"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Pencil, Plus, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { Faq } from "@/lib/types";

export function FaqManager({ initialFaqs, total }: { initialFaqs: Faq[]; total: number }) {
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Faq | null>(null);
  const [deleting, setDeleting] = useState<Faq | null>(null);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <div className="text-sm text-muted-foreground">{total} FAQ(s)</div>
        <Button onClick={() => setCreating(true)}>
          <Plus />
          Add FAQ
        </Button>
      </div>

      {initialFaqs.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {total === 0 ? "No FAQs yet." : "No FAQs on this page."}
          </CardContent>
        </Card>
      ) : (
        <div className="flex flex-col gap-3">
          {initialFaqs.map((faq) => (
            <Card key={faq.id}>
              <CardContent className="flex items-start justify-between gap-4">
                <div className="flex min-w-0 flex-col gap-1">
                  <div className="font-medium">{faq.question}</div>
                  <div className="line-clamp-2 text-sm text-muted-foreground">{faq.answer}</div>
                </div>
                <div className="flex shrink-0 gap-1">
                  <Button variant="ghost" size="icon-sm" onClick={() => setEditing(faq)}>
                    <Pencil />
                  </Button>
                  <Button variant="ghost" size="icon-sm" onClick={() => setDeleting(faq)}>
                    <Trash2 />
                  </Button>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <FaqFormDialog
        open={creating}
        onOpenChange={setCreating}
        title="Add a new FAQ"
        onSubmit={async (values) => {
          const res = await fetch("/api/faqs", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(values),
          });
          if (!res.ok) {
            toast.error("Failed to create FAQ");
            return false;
          }
          toast.success("Created and embedded");
          router.refresh();
          return true;
        }}
      />

      <FaqFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        title="Edit FAQ"
        initialValues={editing ?? undefined}
        onSubmit={async (values) => {
          if (!editing) return false;
          const res = await fetch(`/api/faqs/${editing.id}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(values),
          });
          if (!res.ok) {
            toast.error("Failed to update FAQ");
            return false;
          }
          toast.success("Updated");
          router.refresh();
          return true;
        }}
      />

      <AlertDialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this FAQ?</AlertDialogTitle>
            <AlertDialogDescription>
              &ldquo;{deleting?.question}&rdquo; will be permanently removed from retrieval.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={async () => {
                if (!deleting) return;
                const res = await fetch(`/api/faqs/${deleting.id}`, { method: "DELETE" });
                if (!res.ok) {
                  toast.error("Failed to delete FAQ");
                  return;
                }
                toast.success("Deleted");
                setDeleting(null);
                router.refresh();
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function FaqFormDialog({
  open,
  onOpenChange,
  title,
  initialValues,
  onSubmit,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  initialValues?: { question: string; answer: string };
  onSubmit: (values: { question: string; answer: string }) => Promise<boolean>;
}) {
  const [question, setQuestion] = useState(initialValues?.question ?? "");
  const [answer, setAnswer] = useState(initialValues?.answer ?? "");
  const [pending, setPending] = useState(false);

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        onOpenChange(next);
        if (next) {
          setQuestion(initialValues?.question ?? "");
          setAnswer(initialValues?.answer ?? "");
        }
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            Changes are embedded into pgvector immediately for retrieval.
          </DialogDescription>
        </DialogHeader>
        <form
          className="flex flex-col gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!question.trim() || !answer.trim()) {
              toast.error("Both fields are required");
              return;
            }
            setPending(true);
            const ok = await onSubmit({ question: question.trim(), answer: answer.trim() });
            setPending(false);
            if (ok) onOpenChange(false);
          }}
        >
          <div className="flex flex-col gap-2">
            <Label htmlFor="faq-question">Question</Label>
            <Input id="faq-question" value={question} onChange={(e) => setQuestion(e.target.value)} />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="faq-answer">Answer</Label>
            <Textarea
              id="faq-answer"
              rows={5}
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button type="submit" disabled={pending}>
              {pending ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
