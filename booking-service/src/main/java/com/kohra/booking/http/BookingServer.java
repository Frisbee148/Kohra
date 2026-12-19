package com.kohra.booking.http;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import com.kohra.booking.exception.BookingException;
import com.kohra.booking.model.*;
import com.kohra.booking.repository.BookingRepository;
import io.javalin.Javalin;
import io.javalin.json.JavalinJackson;

import java.util.List;
import java.util.Map;

public class BookingServer {

    public record GuestIdsRequest(List<String> guestIds) {}

    public static ObjectMapper createObjectMapper() {
        ObjectMapper mapper = new ObjectMapper();
        mapper.registerModule(new JavaTimeModule());
        mapper.disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS);
        return mapper;
    }

    public static Javalin createApp(BookingRepository repository) {
        ObjectMapper mapper = createObjectMapper();
        Javalin app = Javalin.create(config -> {
            config.jsonMapper(new JavalinJackson(mapper, false));
            config.bundledPlugins.enableCors(cors -> cors.addRule(it -> it.anyHost()));
        });

        app.exception(BookingException.class, (ex, ctx) -> {
            ctx.status(ex.getHttpStatus()).json(Map.of(
                    "errorCode", ex.getErrorCode(),
                    "message", ex.getMessage()
            ));
        });

        app.get("/health", ctx -> ctx.json(Map.of(
                "status", "ok",
                "service", "kohra-booking-service"
        )));

        app.post("/api/sample-data/load", ctx -> ctx.json(repository.loadSampleData()));

        app.get("/api/state", ctx -> ctx.json(repository.getStateSnapshot()));

        app.get("/api/trains/{trainId}", ctx -> {
            String trainId = ctx.pathParam("trainId");
            Train train = repository.getTrain(trainId)
                    .orElseThrow(() -> new BookingException("TRAIN_NOT_FOUND", 404, "Train not found: " + trainId));
            ctx.json(train);
        });

        app.get("/api/trains/{trainId}/guests", ctx -> {
            String trainId = ctx.pathParam("trainId");
            ctx.json(repository.getGuestsByTrain(trainId));
        });

        app.post("/api/allocations/by-guests", ctx -> {
            GuestIdsRequest req = ctx.bodyAsClass(GuestIdsRequest.class);
            List<String> ids = req != null && req.guestIds() != null ? req.guestIds() : List.of();
            ctx.json(repository.getAllocationsForGuests(ids));
        });

        app.post("/api/bookings/allocate", ctx -> {
            AllocateSeatsRequest req = ctx.bodyAsClass(AllocateSeatsRequest.class);
            Allocation created = repository.allocateSeats(req);
            ctx.status(201).json(created);
        });

        app.delete("/api/bookings/{allocationId}", ctx -> {
            repository.releaseAllocation(ctx.pathParam("allocationId"));
            ctx.status(204);
        });

        app.post("/api/events/ingest", ctx -> {
            DisruptionEventRequest req = ctx.bodyAsClass(DisruptionEventRequest.class);
            ctx.json(repository.ingestDisruptionEvent(req));
        });

        app.post("/api/proposals", ctx -> {
            Proposal proposal = ctx.bodyAsClass(Proposal.class);
            Proposal saved = repository.saveProposal(proposal);
            ctx.status(201).json(saved);
        });

        app.get("/api/proposals", ctx -> ctx.json(repository.listProposals()));

        app.get("/api/proposals/{proposalId}", ctx -> {
            String proposalId = ctx.pathParam("proposalId");
            Proposal proposal = repository.getProposal(proposalId)
                    .orElseThrow(() -> new BookingException("PROPOSAL_NOT_FOUND", 404, "Proposal not found: " + proposalId));
            ctx.json(proposal);
        });

        app.post("/api/proposals/{proposalId}/approve", ctx -> {
            HostDecisionRequest req = ctx.bodyAsClass(HostDecisionRequest.class);
            ctx.json(repository.approveProposal(ctx.pathParam("proposalId"), req));
        });

        app.post("/api/proposals/{proposalId}/reject", ctx -> {
            HostDecisionRequest req = ctx.bodyAsClass(HostDecisionRequest.class);
            ctx.json(repository.rejectProposal(ctx.pathParam("proposalId"), req));
        });

        app.post("/api/proposals/{proposalId}/commit", ctx -> {
            CommitProposalRequest req = ctx.bodyAsClass(CommitProposalRequest.class);
            ctx.json(repository.commitApprovedProposal(ctx.pathParam("proposalId"), req));
        });

        app.post("/api/audit", ctx -> {
            AuditEvent event = ctx.bodyAsClass(AuditEvent.class);
            repository.recordAuditEvent(event);
            ctx.status(201).json(event);
        });

        app.get("/api/audit", ctx -> ctx.json(repository.listAuditEvents()));

        return app;
    }
}
