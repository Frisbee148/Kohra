import pytest
from kohra_agent.models import (
    Allocation,
    BookingStateSnapshot,
    Cab,
    Guest,
    Train,
)


@pytest.fixture
def sample_snapshot() -> BookingStateSnapshot:
    trains = [
        Train(
            trainId="TR-12002",
            name="Bhopal Shatabdi Express",
            station="NDLS",
            scheduledArrival="08:30",
            revisedArrival="08:30",
            delayMinutes=0,
            status="ON_TIME",
        ),
        Train(
            trainId="TR-12302",
            name="Howrah Rajdhani Express",
            station="NDLS",
            scheduledArrival="10:00",
            revisedArrival="10:00",
            delayMinutes=0,
            status="ON_TIME",
        ),
        Train(
            trainId="TR-12952",
            name="Mumbai Rajdhani Express",
            station="NDLS",
            scheduledArrival="11:30",
            revisedArrival="11:30",
            delayMinutes=0,
            status="ON_TIME",
        ),
    ]
    guests = [
        Guest(guestId="G-01", name="Rajesh Sharma", trainId="TR-12002", groupId="GRP-SHARMA", child=False, guardianId=None, seatsRequired=1),
        Guest(guestId="G-02", name="Meera Sharma", trainId="TR-12002", groupId="GRP-SHARMA", child=False, guardianId=None, seatsRequired=1),
        Guest(guestId="G-03", name="Aarav Sharma", trainId="TR-12002", groupId="GRP-SHARMA", child=True, guardianId="G-01", seatsRequired=1),
        Guest(guestId="G-04", name="Vikram Malhotra", trainId="TR-12002", groupId="GRP-MALHOTRA", child=False, guardianId=None, seatsRequired=1),
        Guest(guestId="G-05", name="Sunita Malhotra", trainId="TR-12002", groupId="GRP-MALHOTRA", child=False, guardianId=None, seatsRequired=1),
        Guest(guestId="G-06", name="Ananya Sen", trainId="TR-12302", groupId="GRP-SEN", child=False, guardianId=None, seatsRequired=1),
        Guest(guestId="G-07", name="Kabir Sen", trainId="TR-12302", groupId="GRP-SEN", child=True, guardianId="G-06", seatsRequired=1),
        Guest(guestId="G-08", name="Devendra Bose", trainId="TR-12302", groupId="GRP-BOSE", child=False, guardianId=None, seatsRequired=1),
        Guest(guestId="G-09", name="Priya Nair", trainId="TR-12952", groupId="GRP-NAIR", child=False, guardianId=None, seatsRequired=1),
        Guest(guestId="G-10", name="Rohan Nair", trainId="TR-12952", groupId="GRP-NAIR", child=False, guardianId=None, seatsRequired=1),
    ]
    cabs = [
        Cab(cabId="CAB-01", label="Innova Crysta (Morning)", vendor="Simulated Delhi Cabs", capacity=6, availableFrom="08:00", availableUntil="10:00", estimatedCost=2800.0, pickupLocation="NDLS Gate 1", pickupInconvenienceScore=1),
        Cab(cabId="CAB-02", label="Swift Dzire (Morning)", vendor="Simulated Delhi Cabs", capacity=4, availableFrom="08:00", availableUntil="10:30", estimatedCost=1800.0, pickupLocation="NDLS Gate 1", pickupInconvenienceScore=1),
        Cab(cabId="CAB-03", label="Innova Hycross (Midday)", vendor="Simulated Capital Fleet", capacity=6, availableFrom="09:30", availableUntil="13:30", estimatedCost=3000.0, pickupLocation="NDLS Gate 2", pickupInconvenienceScore=2),
        Cab(cabId="CAB-04", label="Ertiga XL6 (Late Morning)", vendor="Simulated Capital Fleet", capacity=5, availableFrom="10:30", availableUntil="14:30", estimatedCost=2400.0, pickupLocation="NDLS Gate 2", pickupInconvenienceScore=2),
        Cab(cabId="CAB-05", label="Tempo Mini-Van (Reserve)", vendor="Simulated Winter Reserve", capacity=6, availableFrom="09:00", availableUntil="16:00", estimatedCost=3800.0, pickupLocation="NDLS Ajmeri Gate", pickupInconvenienceScore=4),
    ]
    allocations = [
        Allocation(allocationId="ALLOC-01", guestId="G-01", cabId="CAB-01", pickupTime="08:45", seats=1),
        Allocation(allocationId="ALLOC-02", guestId="G-02", cabId="CAB-01", pickupTime="08:45", seats=1),
        Allocation(allocationId="ALLOC-03", guestId="G-03", cabId="CAB-01", pickupTime="08:45", seats=1),
        Allocation(allocationId="ALLOC-04", guestId="G-04", cabId="CAB-02", pickupTime="08:45", seats=1),
        Allocation(allocationId="ALLOC-05", guestId="G-05", cabId="CAB-02", pickupTime="08:45", seats=1),
        Allocation(allocationId="ALLOC-06", guestId="G-06", cabId="CAB-03", pickupTime="10:15", seats=1),
        Allocation(allocationId="ALLOC-07", guestId="G-07", cabId="CAB-03", pickupTime="10:15", seats=1),
        Allocation(allocationId="ALLOC-08", guestId="G-08", cabId="CAB-03", pickupTime="10:15", seats=1),
        Allocation(allocationId="ALLOC-09", guestId="G-09", cabId="CAB-04", pickupTime="11:45", seats=1),
        Allocation(allocationId="ALLOC-10", guestId="G-10", cabId="CAB-04", pickupTime="11:45", seats=1),
    ]
    return BookingStateSnapshot(
        weddingName="Sharma-Verma Winter Wedding (Simulated - New Delhi)",
        simulatedData=True,
        stateVersion=1,
        hostBudget=25000.0,
        trains=trains,
        guests=guests,
        cabs=cabs,
        allocations=allocations,
        cabOccupiedSeats={"CAB-01": 3, "CAB-02": 2, "CAB-03": 3, "CAB-04": 2, "CAB-05": 0},
        proposals=[],
    )
